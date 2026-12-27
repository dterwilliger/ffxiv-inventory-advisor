using Xunit;

namespace InventoryAdvisor.Tests;

/// <summary>
/// Players and automated runs can open and close the Inventory Advisor status window with
/// /invadvisor open and /invadvisor close without clicking /xlplugins, while every existing
/// subcommand keeps its previous behavior.
/// </summary>
public sealed class PluginCommandTests
{
    [Theory]
    [InlineData("open", PluginCommandAction.OpenWindow)]
    [InlineData("  OPEN  ", PluginCommandAction.OpenWindow)]
    [InlineData("close", PluginCommandAction.CloseWindow)]
    [InlineData("\tClose\r\n", PluginCommandAction.CloseWindow)]
    public void Open_and_close_parse_case_insensitively(string arguments, PluginCommandAction expected)
    {
        Assert.Equal(expected, PluginCommand.Parse(arguments));
        Assert.True(PluginCommand.WorksWhileLoggedOut(expected));
    }

    [Theory]
    [InlineData("", PluginCommandAction.WriteState)]
    [InlineData("   ", PluginCommandAction.WriteState)]
    [InlineData("help", PluginCommandAction.Help)]
    [InlineData("HELP extra", PluginCommandAction.Help)]
    [InlineData("refresh", PluginCommandAction.Refresh)]
    [InlineData("  REFRESH ", PluginCommandAction.Refresh)]
    [InlineData("recommend", PluginCommandAction.Recommend)]
    [InlineData("verdicts", PluginCommandAction.VerdictsStatus)]
    [InlineData("verdicts on", PluginCommandAction.VerdictsOn)]
    [InlineData("verdicts OFF", PluginCommandAction.VerdictsOff)]
    [InlineData("verdicts on extra", PluginCommandAction.VerdictsStatus)]
    [InlineData("triggers", PluginCommandAction.TriggersStatus)]
    [InlineData("triggers on", PluginCommandAction.TriggersOn)]
    [InlineData("triggers off", PluginCommandAction.TriggersOff)]
    [InlineData("triggers off extra", PluginCommandAction.TriggersStatus)]
    [InlineData("open extra", PluginCommandAction.WriteState)]
    [InlineData("close extra", PluginCommandAction.WriteState)]
    public void Existing_subcommands_preserve_behavior(string arguments, PluginCommandAction expected)
    {
        Assert.Equal(expected, PluginCommand.Parse(arguments));
    }

    [Theory]
    [InlineData(PluginCommandAction.WriteState, false)]
    [InlineData(PluginCommandAction.Refresh, false)]
    [InlineData(PluginCommandAction.Recommend, false)]
    [InlineData(PluginCommandAction.Help, true)]
    [InlineData(PluginCommandAction.OpenWindow, true)]
    [InlineData(PluginCommandAction.CloseWindow, true)]
    [InlineData(PluginCommandAction.VerdictsOn, true)]
    [InlineData(PluginCommandAction.TriggersOff, true)]
    public void Window_and_config_commands_work_while_logged_out_while_state_commands_require_login(
        PluginCommandAction action,
        bool expectedWhileLoggedOut)
    {
        Assert.Equal(expectedWhileLoggedOut, PluginCommand.WorksWhileLoggedOut(action));
    }

    [Fact]
    public void Help_lists_open_and_close_alongside_existing_commands()
    {
        Assert.Contains(PluginCommand.HelpLines, line => line.StartsWith("/invadvisor open:", StringComparison.Ordinal));
        Assert.Contains(PluginCommand.HelpLines, line => line.StartsWith("/invadvisor close:", StringComparison.Ordinal));
        Assert.Contains(PluginCommand.HelpLines, line => line.StartsWith("/invadvisor refresh:", StringComparison.Ordinal));
        Assert.Contains(PluginCommand.HelpLines, line => line.StartsWith("/invadvisor triggers on|off:", StringComparison.Ordinal));
    }
}
