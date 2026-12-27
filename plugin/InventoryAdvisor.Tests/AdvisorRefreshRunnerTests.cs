using System.Diagnostics;
using System.Text.Json;
using System.Text.RegularExpressions;
using Xunit;

namespace InventoryAdvisor.Tests;

/// <summary>
/// The packed advisor refresh runner executes hidden, off-thread, one at a time, with a timeout,
/// stops when the plugin unloads, passes --no-market when off, classifies real advisor output into
/// plain messages, flags version mismatches, and never writes trigger files.
/// </summary>
public sealed class AdvisorRefreshRunnerTests : IDisposable
{
    private readonly string root = Directory.CreateTempSubdirectory("advisor-refresh-test-").FullName;

    public void Dispose()
    {
        // A killed child holds this directory as its working directory until it has fully exited, which a
        // loaded PC can delay past the runner's own two-second wait.
        var deadline = DateTime.UtcNow.AddSeconds(30);
        while (true)
        {
            try
            {
                Directory.Delete(this.root, recursive: true);
                return;
            }
            catch (IOException) when (DateTime.UtcNow < deadline)
            {
                Thread.Sleep(100);
            }
        }
    }

    [Fact]
    public void BuildStartInfo_runs_hidden_and_passes_no_market_only_when_off()
    {
        var withMarket = AdvisorRefreshRunner.BuildStartInfo(
            @"C:\plugin\python\python.exe",
            @"C:\plugin\advisor\advisor.py",
            @"C:\cfg\state.json",
            @"C:\cfg\verdicts.json",
            lookUpMarketPrices: true,
            @"C:\plugin");

        Assert.False(withMarket.UseShellExecute);
        Assert.True(withMarket.CreateNoWindow);
        Assert.True(withMarket.RedirectStandardOutput);
        Assert.True(withMarket.RedirectStandardError);
        Assert.Equal(
            [@"C:\plugin\advisor\advisor.py", "verdicts", "--state", @"C:\cfg\state.json", "--out", @"C:\cfg\verdicts.json"],
            withMarket.ArgumentList);
        Assert.Equal("1", withMarket.Environment["PYTHONUTF8"]);

        var withoutMarket = AdvisorRefreshRunner.BuildStartInfo(
            @"C:\plugin\python\python.exe",
            @"C:\plugin\advisor\advisor.py",
            @"C:\cfg\state.json",
            @"C:\cfg\verdicts.json",
            lookUpMarketPrices: false,
            @"C:\plugin");

        Assert.Contains("--no-market", withoutMarket.ArgumentList);
    }

    [Theory]
    [InlineData("error: download of Item.csv failed with HTTP 503")]
    [InlineData("error: <urlopen error [Errno 11001] getaddrinfo failed>")]
    [InlineData("error: <urlopen error [WinError 10061] No connection could be made because the target machine actively refused it>")]
    [InlineData("error: <urlopen error [WinError 10013] An attempt was made to access a socket in a way forbidden by its access permissions>")]
    [InlineData("error: <urlopen error [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed>")]
    [InlineData("error: [WinError 10054] An existing connection was forcibly closed by the remote host")]
    [InlineData("error: [WinError 10053] An established connection was aborted by the software in your host machine")]
    [InlineData("error: [SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol")]
    [InlineData("error: Remote end closed connection without response")]
    [InlineData("error: incomplete response from https://raw.githubusercontent.com/xivapi/ffxiv-datamining/master/csv/en/Item.csv: IncompleteRead(1024 bytes read)")]
    public void ClassifyOutcome_maps_real_advisor_network_errors_to_plain_no_internet_message(string stderr)
    {
        var outcome = AdvisorRefreshRunner.ClassifyOutcome(2, "", stderr, false, false, true);

        Assert.Equal(RefreshPhase.Failed, outcome.Phase);
        Assert.Equal(RefreshFailureKind.NoInternet, outcome.Kind);
        Assert.Contains("internet", outcome.Message, StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public void ClassifyOutcome_says_an_unsaved_answer_was_not_saved()
    {
        // One run saves the answer and refreshes, so the message must say which of the two failed.
        var outcome = AdvisorRefreshRunner.ClassifyOutcome(
            1, "", "0 items match 'no such item'\nanswer not saved", false, false, true);

        Assert.Equal(RefreshPhase.Failed, outcome.Phase);
        Assert.Contains("Could not save your answer", outcome.Message, StringComparison.Ordinal);
    }

    [Fact]
    public void ClassifyOutcome_maps_no_data_timeout_cancel_and_partial_offline_warnings()
    {
        var noState = AdvisorRefreshRunner.ClassifyOutcome(
            2, "", "state.json not found at C:\\cfg\\state.json; pass --state", false, false, true);
        Assert.Equal(RefreshFailureKind.NoData, noState.Kind);

        var badJson = AdvisorRefreshRunner.ClassifyOutcome(
            2, "", "error: Expecting value: line 1 column 1 (char 0)", false, false, true);
        Assert.Equal(RefreshFailureKind.NoData, badJson.Kind);

        var timedOut = AdvisorRefreshRunner.ClassifyOutcome(
            -1, "", "", timedOut: true, cancelled: false, lookUpMarketPrices: true);
        Assert.Equal(RefreshFailureKind.TimedOut, timedOut.Kind);

        var cancelled = AdvisorRefreshRunner.ClassifyOutcome(
            -1, "", "", timedOut: false, cancelled: true, lookUpMarketPrices: true);
        Assert.Equal(RefreshFailureKind.Cancelled, cancelled.Kind);

        var cachedFallback = AdvisorRefreshRunner.ClassifyOutcome(
            0,
            "Wrote 12 verdicts to verdicts.json",
            "WARNING: could not refresh Item.csv for game version 2026.12.25 (<urlopen error [Errno 11001] getaddrinfo failed>); keeping cached copies",
            false,
            false,
            true);
        Assert.Equal(RefreshPhase.Succeeded, cachedFallback.Phase);
        Assert.True(cachedFallback.HasWarning);
        Assert.Contains("cached game data", cachedFallback.Message, StringComparison.OrdinalIgnoreCase);

        var marketOffline = AdvisorRefreshRunner.ClassifyOutcome(
            0, "Wrote 12 verdicts", "market lookup failed (<urlopen error [WinError 10061]>); continuing without prices", false, false, true);
        Assert.Equal(RefreshPhase.Succeeded, marketOffline.Phase);
        Assert.True(marketOffline.HasWarning);
        Assert.Contains("market prices", marketOffline.Message, StringComparison.OrdinalIgnoreCase);

        var marketOffOk = AdvisorRefreshRunner.ClassifyOutcome(
            0, "Wrote 12 verdicts", "", false, false, lookUpMarketPrices: false);
        Assert.Equal(RefreshPhase.Succeeded, marketOffOk.Phase);
        Assert.False(marketOffOk.HasWarning);
        Assert.Contains("market prices off", marketOffOk.Message, StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public void FormatVersionMismatch_flags_older_or_different_advisor_and_clears_when_matching()
    {
        Assert.Null(AdvisorRefreshRunner.FormatVersionMismatch("0.14.0.0", "0.14.0.0"));

        var other = AdvisorRefreshRunner.FormatVersionMismatch("0.13.0.0", "0.14.0.0");
        Assert.NotNull(other);
        Assert.Contains("0.13.0.0", other);
        Assert.Contains("0.14.0.0", other);

        var older = AdvisorRefreshRunner.FormatVersionMismatch(null, "0.14.0.0");
        Assert.NotNull(older);
        Assert.Contains("older advisor", older);
        Assert.Contains("0.14.0.0", older);
    }

    [Fact]
    public void PluginConfig_defaults_are_read_only_with_market_prices_on_and_welcome_not_shown()
    {
        var cfg = new PluginConfig();
        Assert.False(cfg.EnableAutomationTriggers);
        Assert.True(cfg.ShowHoverVerdicts);
        Assert.True(cfg.LookUpMarketPrices);
        Assert.False(cfg.WelcomeWindowShown);

        var parsed = JsonSerializer.Deserialize<VerdictsFile>(
            """{"version":1,"advisorVersion":"0.13.0.0","writtenAt":"2026-12-25T20:00:00Z","verdicts":{}}""",
            new JsonSerializerOptions { PropertyNameCaseInsensitive = true });
        Assert.NotNull(parsed);
        Assert.Equal("0.13.0.0", parsed.AdvisorVersion);
    }

    [Fact]
    public async Task Missing_runtime_and_missing_state_return_plain_failures()
    {
        using var missingRuntime = new AdvisorRefreshRunner(this.root);
        var statePath = Path.Combine(this.root, "state.json");
        var verdictsPath = Path.Combine(this.root, "verdicts.json");
        File.WriteAllText(statePath, "{}");

        Assert.True(missingRuntime.TryBegin());
        var r1 = await missingRuntime.RunAfterBeginAsync(statePath, verdictsPath, lookUpMarketPrices: true);
        Assert.Equal(RefreshPhase.Failed, r1.Phase);
        Assert.Equal(RefreshFailureKind.MissingRuntime, r1.FailureKind);

        var fakePython = Path.Combine(this.root, "python.exe");
        var fakeAdvisor = Path.Combine(this.root, "advisor.py");
        File.WriteAllText(fakePython, "");
        File.WriteAllText(fakeAdvisor, "");
        File.Delete(statePath);

        using var missingState = new AdvisorRefreshRunner(this.root, fakePython, fakeAdvisor);
        Assert.True(missingState.TryBegin());
        var r2 = await missingState.RunAfterBeginAsync(statePath, verdictsPath, lookUpMarketPrices: true);
        Assert.Equal(RefreshPhase.Failed, r2.Phase);
        Assert.Equal(RefreshFailureKind.NoData, r2.FailureKind);
    }

    [Fact]
    public async Task Runner_enforces_single_flight_and_writes_no_trigger_files()
    {
        var configDir = Path.Combine(this.root, "config");
        Directory.CreateDirectory(configDir);
        var statePath = Path.Combine(configDir, "state.json");
        var verdictsPath = Path.Combine(configDir, "verdicts.json");
        File.WriteAllText(statePath, "{}");

        var finishPath = Path.Combine(this.root, "finish");
        var scriptPath = Path.Combine(this.root, "stub_advisor.py");
        File.WriteAllText(scriptPath,
            "import sys, time, pathlib\n"
            + $"while not pathlib.Path({JsonSerializer.Serialize(finishPath)}).exists(): time.sleep(0.05)\n"
            + "out_idx = sys.argv.index('--out') + 1\n"
            + "pathlib.Path(sys.argv[out_idx]).write_text('{\"version\":1,\"verdicts\":{}}', encoding='utf-8')\n"
            + "print('Wrote 0 verdicts')\n");

        using var runner = this.CreateRunner(scriptPath, NeverTimesOut);
        Assert.True(runner.TryBegin());
        Assert.Equal(RefreshPhase.Running, runner.Snapshot.Phase);

        var first = runner.RunAfterBeginAsync(statePath, verdictsPath, lookUpMarketPrices: false);

        // A second start while running is refused (one at a time). The child runs until the finish file appears,
        // so the first run cannot end before this check, however slowly this thread gets here.
        Assert.False(runner.TryBegin());
        File.WriteAllText(finishPath, "");

        var result = await first.WaitAsync(ChildStartLimit);
        Assert.Equal(RefreshPhase.Succeeded, result.Phase);
        Assert.Equal(RefreshPhase.Succeeded, runner.Snapshot.Phase);
        Assert.True(File.Exists(verdictsPath));

        // Refresh never writes any trigger files.
        foreach (var trigger in new[] { "open_recipe.txt", "interact.txt", "command.txt", "login.txt" })
            Assert.False(File.Exists(Path.Combine(configDir, trigger)));
    }

    [Fact]
    public async Task Runner_kills_process_on_timeout()
    {
        var statePath = Path.Combine(this.root, "state.json");
        var verdictsPath = Path.Combine(this.root, "verdicts.json");
        var pidPath = Path.Combine(this.root, "timeout.pid");
        File.WriteAllText(statePath, "{}");

        var scriptPath = Path.Combine(this.root, "slow_advisor.py");
        File.WriteAllText(scriptPath,
            $"import os, time, pathlib\npathlib.Path({JsonSerializer.Serialize(pidPath)}).write_text(str(os.getpid()), encoding='utf-8')\ntime.sleep(600)\n");

        // The test fires the timeout itself, after the child has written its PID. A clock that starts with the
        // process could kill a slow starter before that.
        using var timeoutCts = new CancellationTokenSource();
        using var runner = this.CreateRunner(scriptPath, _ => timeoutCts);
        Assert.True(runner.TryBegin());
        var task = runner.RunAfterBeginAsync(statePath, verdictsPath, lookUpMarketPrices: false);
        using var child = OpenStartedChild(pidPath);

        await timeoutCts.CancelAsync();

        var result = await task.WaitAsync(TimeSpan.FromSeconds(30));
        Assert.Equal(RefreshPhase.Failed, result.Phase);
        Assert.Equal(RefreshFailureKind.TimedOut, result.FailureKind);
        Assert.Equal(RefreshPhase.Failed, runner.Snapshot.Phase);
        Assert.True(child.WaitForExit(30_000), $"Child process {child.Id} was still running after kill.");
    }

    [Fact]
    public async Task Runner_times_out_a_run_that_outlasts_its_timeout()
    {
        var python = FindPythonOrFail();

        var statePath = Path.Combine(this.root, "state.json");
        var verdictsPath = Path.Combine(this.root, "verdicts.json");
        File.WriteAllText(statePath, "{}");

        var scriptPath = Path.Combine(this.root, "endless_advisor.py");
        File.WriteAllText(scriptPath, "import time\ntime.sleep(600)\n");

        using var runner = new AdvisorRefreshRunner(this.root, python, scriptPath, TimeSpan.FromSeconds(2));
        Assert.True(runner.TryBegin());
        var result = await runner.RunAfterBeginAsync(statePath, verdictsPath, lookUpMarketPrices: false)
            .WaitAsync(TimeSpan.FromMinutes(2));

        Assert.Equal(RefreshPhase.Failed, result.Phase);
        Assert.Equal(RefreshFailureKind.TimedOut, result.FailureKind);
    }

    [Theory]
    [InlineData(5, "PC is too busy", "Look up market prices")]
    [InlineData(60, "Look up market prices", "PC is too busy")]
    public async Task A_timeout_blames_a_busy_pc_only_when_its_processor_was_in_use(long idlePercent, string says, string leavesOut)
    {
        var statePath = Path.Combine(this.root, "state.json");
        File.WriteAllText(statePath, "{}");
        var scriptPath = Path.Combine(this.root, "endless_advisor.py");
        File.WriteAllText(scriptPath, "import time\ntime.sleep(600)\n");

        using var timedOut = new CancellationTokenSource();
        await timedOut.CancelAsync();
        var readings = new Queue<ProcessorTimes?>([new(1_000, 5_000), new(1_000 + idlePercent, 5_100)]);
        using var runner = new AdvisorRefreshRunner(
            this.root, FindPythonOrFail(), scriptPath, startTimeout: _ => timedOut, readProcessorTimes: readings.Dequeue);
        Assert.True(runner.TryBegin());
        var result = await runner.RunAfterBeginAsync(statePath, Path.Combine(this.root, "verdicts.json"), lookUpMarketPrices: true)
            .WaitAsync(ChildStartLimit);

        Assert.Equal(RefreshFailureKind.TimedOut, result.FailureKind);
        Assert.Contains(says, result.Message, StringComparison.Ordinal);
        Assert.DoesNotContain(leavesOut, result.Message, StringComparison.Ordinal);
    }

    [Fact]
    public void ProcessorTimes_measures_this_pc_and_says_nothing_without_two_readings()
    {
        Assert.Null(ProcessorTimes.BusyShare(null, new ProcessorTimes(1, 2)));
        Assert.Null(ProcessorTimes.BusyShare(new ProcessorTimes(1, 2), new ProcessorTimes(1, 2)));
        if (!OperatingSystem.IsWindows())
            return;

        var before = ProcessorTimes.Read();
        Thread.Sleep(200);
        var after = ProcessorTimes.Read();
        var elapsed = TimeSpan.FromTicks(after!.Value.Total - before!.Value.Total);

        Assert.True(elapsed >= TimeSpan.FromSeconds(0.1 * Environment.ProcessorCount), $"Only {elapsed} passed over all cores.");
        Assert.InRange(ProcessorTimes.BusyShare(before, after)!.Value, 0, 1);
    }

    [Fact]
    public async Task Runner_starts_at_low_priority_and_raises_only_a_long_run()
    {
        // Elsewhere, raising a process's priority again needs administrator rights.
        if (!OperatingSystem.IsWindows())
            return;

        var raiseNow = new TaskCompletionSource();
        await this.WithSleepingChild(_ => raiseNow.Task, async child =>
        {
            Assert.Equal(ProcessPriorityClass.BelowNormal, child.PriorityClass);
            raiseNow.SetResult();
            await WaitForNormalPriority(child);
        });

        // The plugin's own wait, not one the test controls.
        await this.WithSleepingChild(null, WaitForNormalPriority);
    }

    [Fact]
    public async Task Dispose_stops_running_refresh_promptly()
    {
        var statePath = Path.Combine(this.root, "state.json");
        var verdictsPath = Path.Combine(this.root, "verdicts.json");
        var pidPath = Path.Combine(this.root, "dispose.pid");
        File.WriteAllText(statePath, "{}");

        var scriptPath = Path.Combine(this.root, "sleep_advisor.py");
        File.WriteAllText(scriptPath,
            $"import os, time, pathlib\npathlib.Path({JsonSerializer.Serialize(pidPath)}).write_text(str(os.getpid()), encoding='utf-8')\ntime.sleep(600)\n");

        using var runner = this.CreateRunner(scriptPath, NeverTimesOut);
        Assert.True(runner.TryBegin());
        var task = runner.RunAfterBeginAsync(statePath, verdictsPath, lookUpMarketPrices: false);

        using var child = OpenStartedChild(pidPath);

        runner.Dispose();

        var result = await task.WaitAsync(TimeSpan.FromSeconds(30));
        Assert.Equal(RefreshPhase.Failed, result.Phase);
        Assert.Equal(RefreshFailureKind.Cancelled, result.FailureKind);
        Assert.False(runner.TryBegin());
        Assert.True(child.WaitForExit(30_000), $"Child process {child.Id} was still running after unload.");
    }

    [Fact]
    public async Task Dispose_before_the_runner_waits_on_its_child_still_reports_cancelled()
    {
        var statePath = Path.Combine(this.root, "state.json");
        var verdictsPath = Path.Combine(this.root, "verdicts.json");
        File.WriteAllText(statePath, "{}");

        var scriptPath = Path.Combine(this.root, "endless_advisor.py");
        File.WriteAllText(scriptPath, "import time\ntime.sleep(600)\n");

        // The runner starts its timeout after the child and before it waits on the child, so unloading from there
        // lands in the gap that a loaded PC can stretch.
        AdvisorRefreshRunner? runner = null;
        runner = this.CreateRunner(scriptPath, after =>
        {
            runner!.Dispose();
            return NeverTimesOut(after);
        });
        Assert.True(runner.TryBegin());
        var result = await runner.RunAfterBeginAsync(statePath, verdictsPath, lookUpMarketPrices: false)
            .WaitAsync(ChildStartLimit);

        Assert.Equal(RefreshPhase.Failed, result.Phase);
        Assert.Equal(RefreshFailureKind.Cancelled, result.FailureKind);
    }

    /// <summary>Bounds a hang; no test needs the child to be quick.</summary>
    private static readonly TimeSpan ChildStartLimit = TimeSpan.FromMinutes(2);

    /// <summary>
    /// Raises the child to Normal priority at once. At BelowNormal, a PC whose cores are all busy can leave
    /// Python without a turn for longer than any sensible limit: over 100 s was measured, against under 1 s at Normal.
    /// </summary>
    private AdvisorRefreshRunner CreateRunner(string scriptPath, Func<TimeSpan, CancellationTokenSource> startTimeout) =>
        new(this.root, FindPythonOrFail(), scriptPath, startTimeout: startTimeout, waitToRaisePriority: _ => Task.CompletedTask);

    private async Task WithSleepingChild(Func<CancellationToken, Task>? waitToRaisePriority, Func<Process, Task> check)
    {
        var statePath = Path.Combine(this.root, "state.json");
        File.WriteAllText(statePath, "{}");
        var scriptPath = Path.Combine(this.root, "sleep_advisor.py");
        File.WriteAllText(scriptPath, "import time\ntime.sleep(600)\n");

        // The runner logs the process ID once the priority is set, so the check needs no turn of the child's own.
        var started = new TaskCompletionSource<int>();
        using var runner = new AdvisorRefreshRunner(
            this.root, FindPythonOrFail(), scriptPath, startTimeout: NeverTimesOut, waitToRaisePriority: waitToRaisePriority,
            logInfo: line =>
            {
                if (Regex.Match(line, @"^Started .*\(pid (\d+)") is { Success: true } match)
                    started.TrySetResult(int.Parse(match.Groups[1].Value));
            });
        Assert.True(runner.TryBegin());
        var run = runner.RunAfterBeginAsync(statePath, Path.Combine(this.root, "verdicts.json"), lookUpMarketPrices: false);
        using var child = Process.GetProcessById(await started.Task.WaitAsync(ChildStartLimit));
        await check(child);

        runner.Dispose();
        await run.WaitAsync(TimeSpan.FromSeconds(30));
        Assert.True(child.WaitForExit(30_000), $"Child process {child.Id} was still running after unload.");
    }

    private static async Task WaitForNormalPriority(Process child)
    {
        var deadline = DateTime.UtcNow.Add(ChildStartLimit);
        while (child.PriorityClass != ProcessPriorityClass.Normal)
        {
            Assert.True(DateTime.UtcNow < deadline, $"Child process {child.Id} stayed at {child.PriorityClass}.");
            await Task.Delay(50);
            child.Refresh();
        }
    }

    private static CancellationTokenSource NeverTimesOut(TimeSpan after) => new();

    private static Process OpenStartedChild(string pidPath)
    {
        // Opening the handle while the child is alive makes a later WaitForExit cover the whole exit, including the
        // release of its hold on the test directory.
        var child = Process.GetProcessById(WaitForPidFile(pidPath, ChildStartLimit));
        _ = child.SafeHandle;
        return child;
    }

    private static int WaitForPidFile(string pidPath, TimeSpan timeout)
    {
        var deadline = DateTime.UtcNow.Add(timeout);
        while (DateTime.UtcNow < deadline)
        {
            try
            {
                if (File.Exists(pidPath) && int.TryParse(File.ReadAllText(pidPath).Trim(), out var pid) && pid > 0)
                    return pid;
            }
            catch (IOException)
            {
                // The child process may still be flushing the PID file.
            }
            Thread.Sleep(25);
        }

        Assert.Fail($"Child process did not write a valid integer PID to {pidPath} within {timeout.TotalSeconds:0.#}s.");
        return 0;
    }

    internal static string FindPythonOrFail()
    {
        // Prefer the packed embeddable runtime built beside the plugin so tests work even when system Python is off PATH.
        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        while (dir != null)
        {
            var packed = Path.Combine(dir.FullName, "plugin", "InventoryAdvisor", "obj", "python-runtime", "python.exe");
            if (File.Exists(packed))
                return packed;
            dir = dir.Parent;
        }

        var candidates = OperatingSystem.IsWindows()
            ? new[] { "python.exe", "python3.exe" }
            : new[] { "python3", "python" };
        var pathVar = Environment.GetEnvironmentVariable("PATH") ?? string.Empty;
        foreach (var entry in pathVar.Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries))
        {
            foreach (var name in candidates)
            {
                var full = Path.Combine(entry.Trim(), name);
                if (File.Exists(full))
                    return full;
            }
        }

        Assert.Fail("Neither the packed python-runtime nor Python on PATH was found for refresh runner tests.");
        return string.Empty;
    }
}
