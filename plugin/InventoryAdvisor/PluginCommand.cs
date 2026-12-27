namespace InventoryAdvisor;

public enum PluginCommandAction
{
    WriteState,
    Help,
    OpenWindow,
    CloseWindow,
    VerdictsOn,
    VerdictsOff,
    VerdictsStatus,
    TriggersOn,
    TriggersOff,
    TriggersStatus,
    Refresh,
    Recommend,
}

public static class PluginCommand
{
    public static IReadOnlyList<string> HelpLines { get; } =
    [
        "/invadvisor: save your items to state.json now.",
        "/invadvisor open: open the status window.",
        "/invadvisor close: close the status window.",
        "/invadvisor refresh: save your items and refresh hover advice.",
        "/invadvisor help: this list.",
        "/invadvisor recommend: ask the game's Recommended Gear for every job again.",
        "/invadvisor verdicts on|off: advice when you hover an item.",
        "/invadvisor triggers on|off: trigger files for scripts, off by default.",
        "Status window: /invadvisor open (or /xlplugins, Inventory Advisor, Open).",
    ];

    public static PluginCommandAction Parse(string? arguments)
    {
        var trimmed = (arguments ?? string.Empty).Trim();
        var words = trimmed.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries);
        if (words.Length == 0)
            return PluginCommandAction.WriteState;

        if (words[0].Equals("help", StringComparison.OrdinalIgnoreCase))
            return PluginCommandAction.Help;

        if (words.Length == 1 && words[0].Equals("open", StringComparison.OrdinalIgnoreCase))
            return PluginCommandAction.OpenWindow;

        if (words.Length == 1 && words[0].Equals("close", StringComparison.OrdinalIgnoreCase))
            return PluginCommandAction.CloseWindow;

        if (words[0].Equals("verdicts", StringComparison.OrdinalIgnoreCase))
        {
            var arg = words.Length > 1 ? words[1] : string.Empty;
            if (words.Length <= 2 && arg.Equals("on", StringComparison.OrdinalIgnoreCase))
                return PluginCommandAction.VerdictsOn;
            if (words.Length <= 2 && arg.Equals("off", StringComparison.OrdinalIgnoreCase))
                return PluginCommandAction.VerdictsOff;
            return PluginCommandAction.VerdictsStatus;
        }

        if (words[0].Equals("triggers", StringComparison.OrdinalIgnoreCase))
        {
            var arg = words.Length > 1 ? words[1] : string.Empty;
            if (words.Length <= 2 && arg.Equals("on", StringComparison.OrdinalIgnoreCase))
                return PluginCommandAction.TriggersOn;
            if (words.Length <= 2 && arg.Equals("off", StringComparison.OrdinalIgnoreCase))
                return PluginCommandAction.TriggersOff;
            return PluginCommandAction.TriggersStatus;
        }

        if (trimmed.Equals("refresh", StringComparison.OrdinalIgnoreCase))
            return PluginCommandAction.Refresh;

        if (trimmed.Equals("recommend", StringComparison.OrdinalIgnoreCase))
            return PluginCommandAction.Recommend;

        return PluginCommandAction.WriteState;
    }

    /// <summary>Commands that work at the title screen or character select without writing state.json.</summary>
    public static bool WorksWhileLoggedOut(PluginCommandAction action) => action is
        PluginCommandAction.Help or
        PluginCommandAction.OpenWindow or
        PluginCommandAction.CloseWindow or
        PluginCommandAction.VerdictsOn or
        PluginCommandAction.VerdictsOff or
        PluginCommandAction.VerdictsStatus or
        PluginCommandAction.TriggersOn or
        PluginCommandAction.TriggersOff or
        PluginCommandAction.TriggersStatus;
}
