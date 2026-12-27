using Xunit;

namespace InventoryAdvisor.Tests;

/// <summary>
/// The status window shows when each retainer was last read, matching the armoire and dresser.
/// </summary>
public sealed class RetainerStatusTextTests
{
    private static readonly DateTime Now = new(2026, 12, 25, 22, 0, 0, DateTimeKind.Utc);

    [Fact]
    public void All_read_retainers_show_each_retainers_last_read_age()
    {
        var roster = new RetainerRoster(
            Count: 2,
            Read:
            [
                new SavedRetainerInfo("Kitaret", Now.AddHours(-2)),
                new SavedRetainerInfo("Ironkeeper", Now.AddDays(-3)),
            ],
            ToOpen: [],
            Unlisted: false);

        var (done, detail) = RetainerStatusText.FormatLine(roster, [], Now);

        Assert.True(done);
        Assert.Equal("all 2 read: Kitaret (2h ago), Ironkeeper (3d ago)", detail);
    }

    [Fact]
    public void Partial_roster_still_shows_when_already_read_retainers_were_seen()
    {
        var roster = new RetainerRoster(
            Count: 2,
            Read: [new SavedRetainerInfo("Ironkeeper", Now.AddMinutes(-15))],
            ToOpen: ["Kitaret"],
            Unlisted: false);

        var (done, detail) = RetainerStatusText.FormatLine(roster, [], Now);

        Assert.False(done);
        Assert.Equal("open Kitaret at a summoning bell; read: Ironkeeper (15m ago)", detail);
    }

    [Fact]
    public void Saved_retainers_before_bell_list_loads_include_last_read_ages()
    {
        var saved = new[]
        {
            new SavedRetainerInfo("Kitaret", Now.AddDays(-1)),
            new SavedRetainerInfo("Quill'keeper", null),
        };

        var (done, detail) = RetainerStatusText.FormatLine(null, saved, Now);

        Assert.False(done);
        Assert.Equal("saved earlier, not checked for this character: Kitaret (1d ago), Quill'keeper (date unknown). Use a summoning bell", detail);
    }
}
