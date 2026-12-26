namespace InventoryAdvisor;

/// <summary>
/// Writes advisor.cmd in the plugin's config folder so scripts and agents on a Windows PC without
/// system Python have one fixed command pointing at the installed plugin's packed Python and advisor.
/// </summary>
internal static class AdvisorWrapper
{
    public const string WrapperFileName = "advisor.cmd";

    public static string BuildCmdContents(string configDirectory, string pluginDirectory)
    {
        var fullConfig = Path.GetFullPath(configDirectory);
        var fullPlugin = Path.GetFullPath(pluginDirectory);
        var relative = Path.GetRelativePath(fullConfig, fullPlugin);

        string pythonExpr;
        string advisorExpr;
        if (Path.IsPathRooted(relative))
        {
            pythonExpr = EscapeBatchPercent(Path.Combine(fullPlugin, "python", "python.exe").Replace('/', '\\'));
            advisorExpr = EscapeBatchPercent(Path.Combine(fullPlugin, "advisor", "advisor.py").Replace('/', '\\'));
        }
        else
        {
            var relPrefix = relative == "." ? string.Empty : relative.Replace('/', '\\').TrimEnd('\\') + "\\";
            pythonExpr = "%~dp0" + EscapeBatchPercent(relPrefix + @"python\python.exe");
            advisorExpr = "%~dp0" + EscapeBatchPercent(relPrefix + @"advisor\advisor.py");
        }

        return $"@echo off\r\n\"{pythonExpr}\" \"{advisorExpr}\" %*\r\nexit /b %ERRORLEVEL%\r\n";
    }

    /// <summary>Writes advisor.cmd atomically when missing or changed. Returns the wrapper path.</summary>
    public static string WriteWrapper(string configDirectory, string pluginDirectory)
    {
        Directory.CreateDirectory(configDirectory);
        var targetPath = Path.Combine(configDirectory, WrapperFileName);
        var contents = BuildCmdContents(configDirectory, pluginDirectory);

        if (File.Exists(targetPath))
        {
            try
            {
                if (string.Equals(File.ReadAllText(targetPath), contents, StringComparison.Ordinal))
                    return targetPath;
            }
            catch (IOException)
            {
                // Rewrite below if the existing wrapper could not be read.
            }
        }

        var tmpPath = targetPath + ".tmp";
        File.WriteAllText(tmpPath, contents);
        File.Move(tmpPath, targetPath, overwrite: true);
        return targetPath;
    }

    private static string EscapeBatchPercent(string value) => value.Replace("%", "%%");
}
