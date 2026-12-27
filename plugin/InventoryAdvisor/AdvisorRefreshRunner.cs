using System.Diagnostics;

namespace InventoryAdvisor;

internal enum AdviceChoice { Keep, StopKeeping, Yes, No, ClearLook }

internal readonly record struct ItemAnswer(uint ItemId, bool Gear, AdviceChoice Choice)
{
    public string[] Arguments()
    {
        var id = this.ItemId.ToString(System.Globalization.CultureInfo.InvariantCulture);
        return this.Choice switch
        {
            AdviceChoice.Keep => [this.Gear ? "bagmess" : "cleanup", "keep", id],
            AdviceChoice.StopKeeping => [this.Gear ? "bagmess" : "cleanup", "unkeep", id],
            AdviceChoice.Yes when this.Gear => ["bagmess", "glamour", "yes", id],
            AdviceChoice.No when this.Gear => ["bagmess", "glamour", "no", id],
            AdviceChoice.ClearLook when this.Gear => ["bagmess", "glamour", "forget", id],
            _ => throw new InvalidOperationException("Only gear has a look."),
        };
    }
}

internal enum RefreshPhase
{
    Idle,
    Running,
    Succeeded,
    Failed,
}

internal enum RefreshFailureKind
{
    None,
    MissingRuntime,
    NoData,
    NoInternet,
    TimedOut,
    Cancelled,
    Failed,
}

internal sealed record RefreshSnapshot(
    RefreshPhase Phase,
    DateTime? StartedAtUtc,
    DateTime? FinishedAtUtc,
    RefreshFailureKind FailureKind,
    string Message,
    bool HasWarning)
{
    public static readonly RefreshSnapshot Idle = new(
        RefreshPhase.Idle,
        StartedAtUtc: null,
        FinishedAtUtc: null,
        RefreshFailureKind.None,
        Message: string.Empty,
        HasWarning: false);
}

/// <summary>
/// Runs the packed Python advisor ("verdicts") off the game's main thread, hidden, one run at a time,
/// with a timeout, and stops any running process when the plugin unloads. A run starts at low priority and is
/// raised to normal once it outlasts <see cref="RaisePriorityAfter"/>.
/// Never writes trigger files or sends game input.
/// </summary>
internal sealed class AdvisorRefreshRunner : IDisposable
{
    public static readonly TimeSpan DefaultTimeout = TimeSpan.FromSeconds(180);

    /// <summary>
    /// Low priority gives the game the processor first, but while other programs keep every core busy, Windows
    /// gives a low-priority process almost no turns and the run would time out. Most runs end before this.
    /// </summary>
    public static readonly TimeSpan RaisePriorityAfter = TimeSpan.FromSeconds(3);

    private const double BusyProcessorShare = 0.9;

    private readonly string pluginDirectory;
    private readonly string pythonExePath;
    private readonly string advisorScriptPath;
    private readonly TimeSpan timeout;
    private readonly Func<TimeSpan, CancellationTokenSource> startTimeout;
    private readonly Func<CancellationToken, Task> waitToRaisePriority;
    private readonly Func<ProcessorTimes?> readProcessorTimes;
    private readonly Action<string>? logInfo;
    private readonly Action<string>? logWarning;
    private readonly Action<Exception, string>? logError;

    private readonly object gate = new();
    private readonly CancellationTokenSource disposeCts = new();
    private bool disposed;
    private bool running;
    private Process? activeProcess;
    private volatile RefreshSnapshot current = RefreshSnapshot.Idle;

    public AdvisorRefreshRunner(
        string pluginDirectory,
        TimeSpan? timeout = null,
        Action<string>? logInfo = null,
        Action<string>? logWarning = null,
        Action<Exception, string>? logError = null)
        : this(
            pluginDirectory,
            Path.Combine(pluginDirectory, "python", "python.exe"),
            Path.Combine(pluginDirectory, "advisor", "advisor.py"),
            timeout,
            logInfo,
            logWarning,
            logError)
    {
    }

    internal AdvisorRefreshRunner(
        string pluginDirectory,
        string pythonExePath,
        string advisorScriptPath,
        TimeSpan? timeout = null,
        Action<string>? logInfo = null,
        Action<string>? logWarning = null,
        Action<Exception, string>? logError = null,
        Func<TimeSpan, CancellationTokenSource>? startTimeout = null,
        Func<CancellationToken, Task>? waitToRaisePriority = null,
        Func<ProcessorTimes?>? readProcessorTimes = null)
    {
        this.startTimeout = startTimeout ?? (after => new CancellationTokenSource(after));
        this.waitToRaisePriority = waitToRaisePriority ?? (stop => Task.Delay(RaisePriorityAfter, stop));
        this.readProcessorTimes = readProcessorTimes ?? ProcessorTimes.Read;
        this.pluginDirectory = pluginDirectory;
        this.pythonExePath = pythonExePath;
        this.advisorScriptPath = advisorScriptPath;
        this.timeout = timeout ?? DefaultTimeout;
        this.logInfo = logInfo;
        this.logWarning = logWarning;
        this.logError = logError;
    }

    /// <summary>Lock-free read for the game's draw thread so UI rendering never waits on process startup.</summary>
    public RefreshSnapshot Snapshot => this.current;

    /// <summary>
    /// Reserves the single-flight slot so only one refresh can run at a time (including while state.json
    /// is being saved). Returns false if a refresh is already running or the runner is disposed.
    /// </summary>
    public bool TryBegin()
    {
        lock (this.gate)
        {
            if (this.disposed || this.running)
                return false;

            this.running = true;
            this.current = new RefreshSnapshot(
                RefreshPhase.Running,
                StartedAtUtc: DateTime.UtcNow,
                FinishedAtUtc: null,
                RefreshFailureKind.None,
                Message: "Refreshing advice...",
                HasWarning: false);
            return true;
        }
    }

    /// <summary>Completes a reserved refresh with a failure before the subprocess starts (e.g. state.json save failed).</summary>
    public RefreshSnapshot CompleteWithFailure(RefreshFailureKind kind, string message, Action<RefreshSnapshot>? onFinished = null)
    {
        RefreshSnapshot result;
        lock (this.gate)
        {
            var started = this.current.StartedAtUtc;
            this.running = false;
            result = new RefreshSnapshot(
                RefreshPhase.Failed,
                StartedAtUtc: started,
                FinishedAtUtc: DateTime.UtcNow,
                FailureKind: kind,
                Message: message,
                HasWarning: false);
            this.current = result;
        }

        onFinished?.Invoke(result);
        return result;
    }

    /// <summary>
    /// Starts the packed advisor subprocess for a refresh already reserved with <see cref="TryBegin"/>.
    /// Runs off-thread and invokes <paramref name="onFinished"/> when done. With an
    /// <paramref name="answer"/>, the same process saves it before writing the advice.
    /// </summary>
    public Task<RefreshSnapshot> RunAfterBeginAsync(
        string statePath,
        string verdictsPath,
        bool lookUpMarketPrices,
        Action<RefreshSnapshot>? onFinished = null,
        ItemAnswer? answer = null)
    {
        return Task.Run(() => this.Execute(statePath, verdictsPath, lookUpMarketPrices, onFinished, answer));
    }

    internal static ProcessStartInfo BuildStartInfo(
        string pythonExePath,
        string advisorScriptPath,
        string statePath,
        string verdictsPath,
        bool lookUpMarketPrices,
        string workingDirectory,
        ItemAnswer? answer = null)
    {
        var psi = new ProcessStartInfo
        {
            FileName = pythonExePath,
            WorkingDirectory = workingDirectory,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        };
        psi.ArgumentList.Add(advisorScriptPath);
        psi.Environment["PYTHONIOENCODING"] = "utf-8";
        psi.Environment["PYTHONUTF8"] = "1";
        psi.ArgumentList.Add("verdicts");
        psi.ArgumentList.Add("--state");
        psi.ArgumentList.Add(statePath);
        psi.ArgumentList.Add("--out");
        psi.ArgumentList.Add(verdictsPath);
        if (!lookUpMarketPrices)
            psi.ArgumentList.Add("--no-market");
        if (answer is { } choice)
        {
            // Last: --answer takes every word after it.
            psi.ArgumentList.Add("--answer");
            foreach (var word in choice.Arguments())
                psi.ArgumentList.Add(word);
        }

        return psi;
    }

    internal static (RefreshPhase Phase, RefreshFailureKind Kind, string Message, bool HasWarning) ClassifyOutcome(
        int exitCode,
        string stdout,
        string stderr,
        bool timedOut,
        bool cancelled,
        bool lookUpMarketPrices,
        bool processorBusy = false)
    {
        if (cancelled)
            return (RefreshPhase.Failed, RefreshFailureKind.Cancelled, "Refresh stopped because the plugin unloaded.", false);

        if (timedOut && processorBusy)
            return (RefreshPhase.Failed, RefreshFailureKind.TimedOut, "Refresh stopped: your PC is too busy. Close other heavy programs, then try again.", false);

        if (timedOut)
            return (RefreshPhase.Failed, RefreshFailureKind.TimedOut, "Refresh took too long and was stopped. Try again, or untick Look up market prices.", false);

        var combined = $"{stderr}\n{stdout}";

        if (exitCode != 0 && ContainsAny(combined, "answer not saved"))
            return (RefreshPhase.Failed, RefreshFailureKind.Failed, "Could not save your answer. Refresh advice and try again.", false);

        if (exitCode == 0)
        {
            var marketFailed = lookUpMarketPrices && ContainsAny(combined,
                "market lookup failed",
                "continuing without prices");
            var cachedFallback = ContainsAny(combined, "keeping cached copies");
            var gearLeftOut = ContainsAny(combined, "gear is left out of verdicts.json");

            if (marketFailed && gearLeftOut)
                return (RefreshPhase.Succeeded, RefreshFailureKind.None, "Advice refreshed without market prices or gear (could not reach the internet).", true);
            if (cachedFallback && marketFailed)
                return (RefreshPhase.Succeeded, RefreshFailureKind.None, "Advice refreshed with cached game data and no market prices (could not reach the internet).", true);
            if (cachedFallback)
                return (RefreshPhase.Succeeded, RefreshFailureKind.None, "Advice refreshed using cached game data (could not reach the internet to check for patch updates).", true);
            if (marketFailed)
                return (RefreshPhase.Succeeded, RefreshFailureKind.None, "Advice refreshed, but market prices could not be fetched (offline or Universalis unavailable).", true);
            if (gearLeftOut)
                return (RefreshPhase.Succeeded, RefreshFailureKind.None, "Advice refreshed for materials, but gear advice was left out (see dalamud.log).", true);

            var msg = lookUpMarketPrices
                ? "Advice refreshed."
                : "Advice refreshed (market prices off).";
            return (RefreshPhase.Succeeded, RefreshFailureKind.None, msg, false);
        }

        if (ContainsAny(combined,
            "state.json not found",
            "Expecting value: line",
            "Unterminated string",
            "Extra data: line"))
        {
            return (RefreshPhase.Failed, RefreshFailureKind.NoData, "No saved item data was ready to read. Log in to a character, open your storage, and try again.", false);
        }

        if (ContainsAny(combined,
            "<urlopen error",
            "[WinError 100",
            "[SSL:",
            "download of ",
            "incomplete response from",
            "incomplete error response from",
            "corrupt gzip response from",
            "Remote end closed connection",
            "timed out"))
        {
            return (RefreshPhase.Failed, RefreshFailureKind.NoInternet, "Could not reach the internet to download game data. Check your connection and try again.", false);
        }

        return (RefreshPhase.Failed, RefreshFailureKind.Failed, $"Refresh failed (exit code {exitCode}). See dalamud.log for details.", false);
    }

    internal static string? FormatVersionMismatch(string? adviceVersion, string pluginVersion)
    {
        if (string.IsNullOrWhiteSpace(pluginVersion))
            return null;
        if (string.IsNullOrWhiteSpace(adviceVersion))
            return $"This advice was made by an older advisor (this plugin is {pluginVersion}). Press Refresh advice to update it.";
        if (!string.Equals(adviceVersion.Trim(), pluginVersion.Trim(), StringComparison.OrdinalIgnoreCase))
            return $"This advice was made by advisor {adviceVersion.Trim()} (this plugin is {pluginVersion.Trim()}). Press Refresh advice to update it.";
        return null;
    }

    private RefreshSnapshot Execute(
        string statePath,
        string verdictsPath,
        bool lookUpMarketPrices,
        Action<RefreshSnapshot>? onFinished,
        ItemAnswer? answer)
    {
        if (!File.Exists(this.pythonExePath) || !File.Exists(this.advisorScriptPath))
        {
            this.logWarning?.Invoke(
                $"Packed advisor missing: python='{this.pythonExePath}' (exists={File.Exists(this.pythonExePath)}), advisor='{this.advisorScriptPath}' (exists={File.Exists(this.advisorScriptPath)})");
            return this.CompleteWithFailure(
                RefreshFailureKind.MissingRuntime,
                "The packed advisor files were not found in this plugin folder. Reinstall Inventory Advisor to restore them.",
                onFinished);
        }

        if (!File.Exists(statePath))
        {
            this.logWarning?.Invoke($"Refresh skipped: state.json not found at {statePath}");
            return this.CompleteWithFailure(
                RefreshFailureKind.NoData,
                "No saved item data yet. Log in to a character and try again.",
                onFinished);
        }

        Process? process = null;
        var timedOut = false;
        var cancelled = false;

        try
        {
            lock (this.gate)
            {
                if (this.disposed)
                    return this.CompleteWithFailure(RefreshFailureKind.Cancelled, "Refresh stopped because the plugin unloaded.", onFinished);
            }

            var psi = BuildStartInfo(
                this.pythonExePath,
                this.advisorScriptPath,
                statePath,
                verdictsPath,
                lookUpMarketPrices,
                this.pluginDirectory, answer);

            process = new Process { StartInfo = psi };
            if (!process.Start())
                return this.CompleteWithFailure(RefreshFailureKind.Failed, "Could not start the packed advisor. See dalamud.log for details.", onFinished);

            // Register the started process under gate; if Dispose ran while Start() was in flight, kill it now.
            var disposedDuringStart = false;
            var disposeToken = CancellationToken.None;
            lock (this.gate)
            {
                if (this.disposed)
                {
                    disposedDuringStart = true;
                }
                else
                {
                    this.activeProcess = process;
                    // Taken here because Dispose may dispose the source at any point after this lock, and a
                    // disposed source no longer hands out its token.
                    disposeToken = this.disposeCts.Token;
                }
            }

            if (disposedDuringStart)
            {
                TryKillProcessTree(process);
                try { process.WaitForExit(2000); } catch { }
                return this.CompleteWithFailure(RefreshFailureKind.Cancelled, "Refresh stopped because the plugin unloaded.", onFinished);
            }

            TrySetPriority(process, ProcessPriorityClass.BelowNormal);
            var processorAtStart = this.readProcessorTimes();

            this.logInfo?.Invoke(
                $"Started packed advisor refresh (pid {process.Id}, market={(lookUpMarketPrices ? "on" : "off")})");

            using var timeoutCts = this.startTimeout(this.timeout);
            using var linkedCts = CancellationTokenSource.CreateLinkedTokenSource(disposeToken, timeoutCts.Token);

            var stdoutTask = process.StandardOutput.ReadToEndAsync();
            var stderrTask = process.StandardError.ReadToEndAsync();

            try
            {
                var exited = process.WaitForExitAsync(linkedCts.Token);
                var raise = this.waitToRaisePriority(linkedCts.Token);
                Task.WaitAny(exited, raise);
                if (!exited.IsCompleted && raise.IsCompletedSuccessfully && TrySetPriority(process, ProcessPriorityClass.Normal))
                    this.logInfo?.Invoke($"Raised the packed advisor (pid {process.Id}) to normal priority because it is still running");
                exited.GetAwaiter().GetResult();
                // When Dispose kills the child before this wait begins, the wait ends without an exception.
                cancelled = process.ExitCode != 0 && disposeToken.IsCancellationRequested;
            }
            catch (OperationCanceledException)
            {
                cancelled = disposeToken.IsCancellationRequested;
                timedOut = !cancelled && timeoutCts.IsCancellationRequested;
                TryKillProcessTree(process);
                try { process.WaitForExit(2000); } catch { }
            }

            var stdout = ReadCompletedText(stdoutTask);
            var stderr = ReadCompletedText(stderrTask);
            var exitCode = process.HasExited ? process.ExitCode : -1;

            var busyShare = ProcessorTimes.BusyShare(processorAtStart, this.readProcessorTimes());

            var (phase, kind, message, hasWarning) = ClassifyOutcome(
                exitCode, stdout, stderr, timedOut, cancelled, lookUpMarketPrices, busyShare >= BusyProcessorShare);

            if (phase == RefreshPhase.Succeeded)
            {
                this.logInfo?.Invoke($"Packed advisor refresh succeeded (exit 0): {FirstLine(stdout) ?? message}");
                if (!string.IsNullOrWhiteSpace(stderr))
                    this.logWarning?.Invoke($"Packed advisor warnings: {Truncate(stderr, 500)}");
            }
            else
            {
                this.logWarning?.Invoke(
                    $"Packed advisor refresh ended ({kind}, exit {exitCode}, processor {(busyShare is { } share ? $"{share:P0} in use" : "use unknown")}): {Truncate(string.IsNullOrWhiteSpace(stderr) ? stdout : stderr, 500)}");
            }

            RefreshSnapshot result;
            lock (this.gate)
            {
                var started = this.current.StartedAtUtc;
                this.running = false;
                this.activeProcess = null;
                result = new RefreshSnapshot(
                    phase,
                    StartedAtUtc: started,
                    FinishedAtUtc: DateTime.UtcNow,
                    FailureKind: kind,
                    Message: message,
                    HasWarning: hasWarning);
                this.current = result;
            }

            onFinished?.Invoke(result);
            return result;
        }
        catch (Exception ex)
        {
            this.logError?.Invoke(ex, "Packed advisor refresh threw an exception");
            TryKillProcessTree(process);
            lock (this.gate)
                this.activeProcess = null;
            return this.CompleteWithFailure(
                RefreshFailureKind.Failed,
                "Could not run the packed advisor. See dalamud.log for details.",
                onFinished);
        }
        finally
        {
            lock (this.gate)
            {
                if (ReferenceEquals(this.activeProcess, process))
                    this.activeProcess = null;
            }
            process?.Dispose();
        }
    }

    public void Dispose()
    {
        Process? toKill;
        lock (this.gate)
        {
            if (this.disposed)
                return;
            this.disposed = true;
            toKill = this.activeProcess;
        }

        try { this.disposeCts.Cancel(); } catch { }
        TryKillProcessTree(toKill);
        if (toKill != null)
        {
            try { toKill.WaitForExit(2000); } catch { }
        }
        this.disposeCts.Dispose();
    }

    private static bool TrySetPriority(Process process, ProcessPriorityClass priority)
    {
        try
        {
            process.PriorityClass = priority;
            return true;
        }
        catch
        {
            // Process may have exited quickly or the OS may disallow priority adjustment.
            return false;
        }
    }

    private static void TryKillProcessTree(Process? process)
    {
        if (process == null)
            return;
        try
        {
            if (!process.HasExited)
                process.Kill(entireProcessTree: true);
        }
        catch
        {
            // Ignore race with natural exit.
        }
    }

    private static string ReadCompletedText(Task<string> task)
    {
        try
        {
            if (task.Wait(1000))
                return task.Result;
        }
        catch
        {
            // Ignore pipe cancellation when process was killed.
        }
        return string.Empty;
    }

    private static bool ContainsAny(string haystack, params string[] needles)
    {
        foreach (var needle in needles)
        {
            if (haystack.Contains(needle, StringComparison.OrdinalIgnoreCase))
                return true;
        }
        return false;
    }

    private static string? FirstLine(string text)
    {
        if (string.IsNullOrWhiteSpace(text))
            return null;
        var idx = text.IndexOfAny(['\r', '\n']);
        return (idx >= 0 ? text[..idx] : text).Trim();
    }

    private static string Truncate(string text, int maxLength)
    {
        var trimmed = text.Trim();
        return trimmed.Length <= maxLength ? trimmed : trimmed[..maxLength] + "...";
    }
}
