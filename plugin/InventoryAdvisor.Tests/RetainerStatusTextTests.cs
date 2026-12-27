using Xunit;

namespace InventoryAdvisor.Tests;

/// <summary>
/// TOF-74, approved plan: one row per retainer with its free slots, and what to do for one not read.
/// </summary>
public sealed class RetainerStatusTextTests
{
    private static readonly DateTime Now = new(2026, 12, 25, 22, 0, 0, DateTimeKind.Utc);

    private static HeldStack Page(int slot) => new("RetainerPage1", slot, 5106, false, 1);

    [Fact]
    public void Each_read_retainer_has_its_free_slots_and_its_last_read_time()
    {
        var rows = Places.Retainers(2,
        [
            new KnownRetainer("Kitaret", [Page(0), Page(1), new("RetainerMarket", 0, 5106, false, 1)], Now.AddHours(-2)),
            new KnownRetainer("Ironkeeper", [], Now.AddDays(-3)),
        ]).ToList();

        Assert.Equal(
            [("Kitaret", 173, "2h ago"), ("Ironkeeper", 175, "3d ago")],
            rows.Select(r => (r.Name, r.Free!.Value, RetainerStatusText.FormatAge(r.ReadAtUtc, Now)!)));
    }

    [Fact]
    public void A_retainer_not_read_yet_says_where_to_open_it_beside_the_read_ones()
    {
        var rows = Places.Retainers(2,
        [
            new KnownRetainer("Kitaret", null, null),
            new KnownRetainer("Ironkeeper", [], Now.AddMinutes(-15)),
        ]).ToList();

        Assert.Equal((null, "open at a bell"), (rows[0].Free, rows[0].Hint));
        Assert.Equal((175, null), (rows[1].Free, rows[1].Hint));
    }

    [Fact]
    public void Retainers_the_game_has_not_listed_yet_keep_their_saved_rows()
    {
        var saved = Places.Retainers(null, [new KnownRetainer("Quill'keeper", [], null)]).ToList();
        var none = Places.Retainers(null, []).ToList();

        Assert.Equal(["Quill'keeper"], saved.Select(r => r.Name));
        Assert.Equal([("Retainers", "open each at a bell")], none.Select(r => (r.Name, r.Hint!)));
        Assert.Empty(Places.Retainers(0, []));
    }
}
