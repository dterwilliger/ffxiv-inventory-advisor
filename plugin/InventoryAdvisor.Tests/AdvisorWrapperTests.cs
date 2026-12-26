using System.Diagnostics;
using Xunit;

namespace InventoryAdvisor.Tests;

/// <summary>
/// advisor.cmd in the plugin config folder points at the installed plugin's packed python.exe
/// and advisor.py by relative path, forwarding arguments and exit codes.
/// </summary>
public sealed class AdvisorWrapperTests : IDisposable
{
    private readonly string root = Directory.CreateTempSubdirectory("advisor wrapper test ").FullName;

    public void Dispose() => Directory.Delete(this.root, recursive: true);

    [Fact]
    public void Wrapper_uses_relative_path_via_script_directory_on_same_drive()
    {
        var configDir = Path.Combine(this.root, "XIVLauncher", "pluginConfigs", "InventoryAdvisor");
        var pluginDir = Path.Combine(this.root, "XIVLauncher", "installedPlugins", "InventoryAdvisor", "0.14.0.0");

        var content = AdvisorWrapper.BuildCmdContents(configDir, pluginDir);

        Assert.Contains("\"%~dp0..\\..\\installedPlugins\\InventoryAdvisor\\0.14.0.0\\python\\python.exe\"", content);
        Assert.Contains("\"%~dp0..\\..\\installedPlugins\\InventoryAdvisor\\0.14.0.0\\advisor\\advisor.py\" %*", content);
        Assert.Contains("exit /b %ERRORLEVEL%", content);
    }

    [Fact]
    public void Wrapper_escapes_percent_signs_in_paths()
    {
        var configDir = Path.Combine(this.root, "cfg");
        var pluginDir = Path.Combine(this.root, "100%plugin");

        var content = AdvisorWrapper.BuildCmdContents(configDir, pluginDir);

        Assert.Contains("100%%plugin\\python\\python.exe", content);
        Assert.Contains("100%%plugin\\advisor\\advisor.py", content);
    }

    [Fact]
    public void WriteWrapper_writes_atomically_and_skips_redundant_writes()
    {
        var configDir = Path.Combine(this.root, "pluginConfigs", "InventoryAdvisor");
        var pluginDir = Path.Combine(this.root, "installedPlugins", "InventoryAdvisor", "0.14.0.0");

        var path = AdvisorWrapper.WriteWrapper(configDir, pluginDir);
        Assert.True(File.Exists(path));
        Assert.False(File.Exists(path + ".tmp"));

        var expectedTimestamp = new DateTime(2026, 1, 1, 0, 0, 0, DateTimeKind.Utc);
        File.SetLastWriteTimeUtc(path, expectedTimestamp);

        // Same target version should leave the existing file untouched.
        AdvisorWrapper.WriteWrapper(configDir, pluginDir);
        Assert.Equal(expectedTimestamp, File.GetLastWriteTimeUtc(path));

        // New installed version updates the relative target.
        var nextPluginDir = Path.Combine(this.root, "installedPlugins", "InventoryAdvisor", "0.15.0.0");
        AdvisorWrapper.WriteWrapper(configDir, nextPluginDir);
        var updated = File.ReadAllText(path);
        Assert.Contains("0.15.0.0\\python\\python.exe", updated);
    }

    [Theory]
    [InlineData(0)]
    [InlineData(1)]
    [InlineData(2)]
    public void Generated_cmd_forwards_quoted_arguments_and_exit_codes_through_cmd_exe(int expectedExitCode)
    {
        if (!OperatingSystem.IsWindows())
            return;

        // Place both folders under paths with spaces to verify quoting in advisor.cmd.
        var configDir = Path.Combine(this.root, "plugin Configs", "InventoryAdvisor");
        var pluginDir = Path.Combine(this.root, "installed Plugins", "InventoryAdvisor", "0.14.0.0");
        var pythonDir = Path.Combine(pluginDir, "python");
        var advisorDir = Path.Combine(pluginDir, "advisor");
        Directory.CreateDirectory(pythonDir);
        Directory.CreateDirectory(advisorDir);

        // Link python\ to the packed or local Python directory via a junction so cmd.exe can invoke
        // python\python.exe with system Python stripped from PATH without copying DLLs.
        var pythonExe = AdvisorRefreshRunnerTests.FindPythonOrFail();
        var pythonSourceDir = Path.GetDirectoryName(pythonExe)!;
        var junctionTarget = pythonDir;
        Directory.Delete(junctionTarget);
        using (var mklink = Process.Start(new ProcessStartInfo
        {
            FileName = "cmd.exe",
            Arguments = $"/c mklink /J \"{junctionTarget}\" \"{pythonSourceDir}\"",
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        })!)
        {
            mklink.WaitForExit(5000);
            Assert.Equal(0, mklink.ExitCode);
        }

        try
        {
            var advisorScript = Path.Combine(advisorDir, "advisor.py");
            File.WriteAllText(advisorScript,
                "import sys, json\n"
                + "print(json.dumps(sys.argv[1:]))\n"
                + $"sys.exit({expectedExitCode})\n");

            var wrapperPath = AdvisorWrapper.WriteWrapper(configDir, pluginDir);

            var psi = new ProcessStartInfo
            {
                FileName = "cmd.exe",
                Arguments = $"/d /c \"\"{wrapperPath}\" cleanup keep \"Copper Ore\" --no-market\"",
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
            };
            // Strip system Python from PATH to prove advisor.cmd uses the relative path, not PATH.
            psi.Environment["PATH"] = Environment.GetFolderPath(Environment.SpecialFolder.System);

            using var proc = Process.Start(psi)!;
            var stdout = proc.StandardOutput.ReadToEnd();
            var stderr = proc.StandardError.ReadToEnd();
            Assert.True(proc.WaitForExit(10000), $"advisor.cmd timed out; stderr={stderr}");

            Assert.Equal(expectedExitCode, proc.ExitCode);
            Assert.Contains("[\"cleanup\", \"keep\", \"Copper Ore\", \"--no-market\"]", stdout);
        }
        finally
        {
            // Remove the directory junction before Dispose deletes the temp tree.
            using var rmdir = Process.Start(new ProcessStartInfo
            {
                FileName = "cmd.exe",
                Arguments = $"/c rmdir \"{junctionTarget}\"",
                UseShellExecute = false,
                CreateNoWindow = true,
            });
            rmdir?.WaitForExit(5000);
        }
    }
}
