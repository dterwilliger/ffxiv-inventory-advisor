using System.Globalization;
using Xunit;

namespace InventoryAdvisor.Tests;

/// <summary>
/// Keeps the last genuine retainer read time across automatic saves after dismissal,
/// updates seenAt when genuinely reopened or changed, and preserves all retainer
/// loading and move safeguards.
/// </summary>
public sealed class RetainerReadTests
{
    private static readonly DateTime T0 = new(2026, 12, 26, 12, 25, 0, DateTimeKind.Utc);

    private static ItemEntry PageItem(string container, int slot, uint itemId, int quantity, bool hq = false) => new()
    {
        Container = container,
        Slot = slot,
        ItemId = itemId,
        Quantity = quantity,
        Hq = hq,
    };

    private static ItemEntry MarketItem(int slot, uint itemId, int quantity, ulong price) => new()
    {
        Container = "RetainerMarket",
        Slot = slot,
        ItemId = itemId,
        Quantity = quantity,
        Price = price,
    };

    private static ItemEntry GilItem(int amount) => new()
    {
        Container = "RetainerGil",
        Slot = 0,
        ItemId = 1,
        Quantity = amount,
    };

    private static DateTime ParseUtc(string value) =>
        DateTimeOffset.Parse(value, CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal).UtcDateTime;

    [Fact]
    public void Dismissed_retainer_keeps_last_genuine_seenAt_and_ages_in_status_window()
    {
        var session = new RetainerBellSession();
        var merger = new RetainerSnapshotMerger();
        var opens = new TransientOpens();
        var retainers = new Dictionary<string, RetainerRecord>();
        var playerBags = new List<ItemEntry> { PageItem("Inventory1", 0, 5106, 20) };
        var kitaretItems = new List<ItemEntry>
        {
            PageItem("RetainerPage1", 0, 5106, 50),
            PageItem("RetainerPage1", 1, 5111, 40),
        };

        // Start away from bell, open bell list, select Kitaret, wait settle delay.
        Assert.False(session.Observe(occupiedSummoningBell: false, retainerListVisible: false, T0).IsRetainerOpen);
        Assert.False(session.Observe(occupiedSummoningBell: true, retainerListVisible: false, T0.AddSeconds(1)).IsRetainerOpen);
        Assert.False(session.Observe(occupiedSummoningBell: true, retainerListVisible: true, T0.AddSeconds(2)).IsRetainerOpen);
        Assert.False(session.Observe(occupiedSummoningBell: true, retainerListVisible: false, T0.AddSeconds(3)).IsRetainerOpen);
        var openTransition = session.Observe(occupiedSummoningBell: true, retainerListVisible: false, T0.AddSeconds(4));
        Assert.True(openTransition.IsRetainerOpen);

        Assert.True(opens.Observe("retainer:1001"));
        var readAt = T0.AddSeconds(4);
        var first = merger.Merge(retainers, new RetainerReadCandidate("1001", "Kitaret", 2, kitaretItems), playerBags, readAt);
        Assert.True(first.Changed);
        Assert.False(first.Stale);
        Assert.Equal(readAt.ToString("o"), retainers["1001"].SeenAt);

        // Dismiss Kitaret back to the bell list and exit the bell.
        var dismiss = session.Observe(occupiedSummoningBell: true, retainerListVisible: true, T0.AddSeconds(20));
        Assert.False(dismiss.IsRetainerOpen);
        Assert.True(dismiss.ClosedRetainer);
        opens.ClearRetainer();

        // Unchanged dismissal flush must not advance seenAt or rewrite retainers.json.
        var flush = merger.Merge(
            retainers,
            new RetainerReadCandidate("1001", "Kitaret", 2, new List<ItemEntry>(kitaretItems)),
            playerBags,
            T0.AddSeconds(21),
            closingFlush: true);
        Assert.False(flush.Changed);
        Assert.Null(merger.ConfirmedRetainerId);
        Assert.Equal(readAt.ToString("o"), retainers["1001"].SeenAt);

        // Exit bell: RetainerPage1 stays loaded and GetActiveRetainer stays stale in game,
        // but the bell session stays closed across automatic saves 2 minutes and 1 hour later.
        Assert.False(session.Observe(occupiedSummoningBell: false, retainerListVisible: false, T0.AddSeconds(25)).IsRetainerOpen);
        Assert.False(session.Observe(occupiedSummoningBell: false, retainerListVisible: false, T0.AddMinutes(2)).IsRetainerOpen);
        Assert.False(session.Observe(occupiedSummoningBell: false, retainerListVisible: false, T0.AddHours(1)).IsRetainerOpen);

        var roster = new RetainerRoster(
            Count: 1,
            Read: [new SavedRetainerInfo("Kitaret", ParseUtc(retainers["1001"].SeenAt))],
            ToOpen: [],
            Unlisted: false);
        var (_, atTwoMin) = RetainerStatusText.FormatLine(roster, [], readAt.AddMinutes(2));
        var (_, atOneHour) = RetainerStatusText.FormatLine(roster, [], readAt.AddHours(1));
        Assert.Equal("all 1 read: Kitaret (2m ago)", atTwoMin);
        Assert.Equal("all 1 read: Kitaret (1h ago)", atOneHour);
    }

    [Fact]
    public void Opening_and_closing_bell_list_without_summoning_never_re_stamps_last_retainer()
    {
        var session = new RetainerBellSession();

        Assert.False(session.Observe(false, false, T0).IsRetainerOpen);
        // Click bell -> brief frame before RetainerList opens -> RetainerList visible.
        Assert.False(session.Observe(true, false, T0.AddMilliseconds(100)).IsRetainerOpen);
        Assert.False(session.Observe(true, true, T0.AddMilliseconds(300)).IsRetainerOpen);

        // Press Escape on RetainerList: addon closes slightly before OccupiedSummoningBell clears.
        var leaving = session.Observe(true, false, T0.AddSeconds(5));
        Assert.False(leaving.IsRetainerOpen);
        Assert.False(session.Observe(true, false, T0.AddSeconds(5).AddMilliseconds(400)).IsRetainerOpen);

        // Bell closes before SummonSettleDelay elapses.
        var exited = session.Observe(false, false, T0.AddSeconds(5).AddMilliseconds(500));
        Assert.False(exited.IsRetainerOpen);
        Assert.False(exited.ClosedRetainer);
    }

    [Fact]
    public void Reopening_same_retainer_later_updates_seenAt_even_when_items_are_unchanged()
    {
        var session = new RetainerBellSession();
        var merger = new RetainerSnapshotMerger();
        var opens = new TransientOpens();
        var retainers = new Dictionary<string, RetainerRecord>();
        var playerBags = new List<ItemEntry> { PageItem("Inventory1", 0, 5106, 20) };
        var kitaretItems = new List<ItemEntry> { PageItem("RetainerPage1", 0, 5106, 50) };

        // First bell visit at T0.
        session.Observe(false, false, T0);
        session.Observe(true, true, T0.AddSeconds(1));
        session.Observe(true, false, T0.AddSeconds(2));
        Assert.True(session.Observe(true, false, T0.AddSeconds(3)).IsRetainerOpen);
        Assert.True(opens.Observe("retainer:1001"));
        var firstRead = T0.AddSeconds(3);
        Assert.True(merger.Merge(retainers, new RetainerReadCandidate("1001", "Kitaret", 1, kitaretItems), playerBags, firstRead).Changed);

        // Dismiss and leave bell.
        Assert.True(session.Observe(true, true, T0.AddSeconds(10)).ClosedRetainer);
        opens.ClearRetainer();
        merger.ForgetConfirmed();
        session.Observe(false, false, T0.AddSeconds(12));

        // Return 1 hour later and summon the same retainer without changing any item.
        var later = T0.AddHours(1);
        Assert.False(session.Observe(true, false, later).IsRetainerOpen);
        Assert.False(session.Observe(true, true, later.AddMilliseconds(200)).IsRetainerOpen);
        Assert.False(session.Observe(true, false, later.AddSeconds(1)).IsRetainerOpen);
        Assert.True(session.Observe(true, false, later.AddSeconds(2)).IsRetainerOpen);

        Assert.True(opens.Observe("retainer:1001"));
        var secondRead = later.AddSeconds(2);
        var reopened = merger.Merge(
            retainers,
            new RetainerReadCandidate("1001", "Kitaret", 1, new List<ItemEntry>(kitaretItems)),
            playerBags,
            secondRead);

        Assert.True(reopened.Changed);
        Assert.Equal(secondRead.ToString("o"), retainers["1001"].SeenAt);
    }

    [Fact]
    public void Unchanged_automatic_write_while_retainer_stays_open_preserves_seenAt_without_rewriting()
    {
        var merger = new RetainerSnapshotMerger();
        var retainers = new Dictionary<string, RetainerRecord>();
        var playerBags = new List<ItemEntry> { PageItem("Inventory1", 0, 5106, 50) };
        var kitaretItems = new List<ItemEntry> { PageItem("RetainerPage1", 0, 5106, 20) };

        Assert.True(merger.Merge(retainers, new RetainerReadCandidate("1001", "Kitaret", 1, kitaretItems), playerBags, T0).Changed);
        Assert.Equal(T0.ToString("o"), retainers["1001"].SeenAt);

        // 30 s later while still open: player bought 10 more Copper Ore, Kitaret is unchanged.
        var playerAfterBuy = new List<ItemEntry> { PageItem("Inventory1", 0, 5106, 60) };
        var idle = merger.Merge(
            retainers,
            new RetainerReadCandidate("1001", "Kitaret", 1, new List<ItemEntry>(kitaretItems)),
            playerAfterBuy,
            T0.AddSeconds(30));

        Assert.False(idle.Changed);
        Assert.False(idle.Stale);
        Assert.Equal(RetainerMergeLogLevel.Debug, idle.LogLevel);
        Assert.Equal(T0.ToString("o"), retainers["1001"].SeenAt);

        // Next, player entrusts 5 stacks (5106..5110) so page count diverges by 5 (> 3) from stale GameItemCount 1.
        // Because the idle check updated the mirrored player baseline, mirrored move detection still passes.
        var playerBeforeEntrust = new List<ItemEntry>
        {
            PageItem("Inventory1", 0, 5106, 60),
            PageItem("Inventory1", 1, 5111, 10),
            PageItem("Inventory1", 2, 5112, 10),
            PageItem("Inventory1", 3, 5113, 10),
            PageItem("Inventory1", 4, 5114, 10),
            PageItem("Inventory1", 5, 5115, 10),
        };
        Assert.False(merger.Merge(
            retainers,
            new RetainerReadCandidate("1001", "Kitaret", 1, new List<ItemEntry>(kitaretItems)),
            playerBeforeEntrust,
            T0.AddSeconds(60)).Changed);

        var playerAfterEntrust = new List<ItemEntry> { PageItem("Inventory1", 0, 5106, 60) };
        var kitaretAfterEntrust = new List<ItemEntry>
        {
            PageItem("RetainerPage1", 0, 5106, 20),
            PageItem("RetainerPage1", 1, 5111, 10),
            PageItem("RetainerPage1", 2, 5112, 10),
            PageItem("RetainerPage1", 3, 5113, 10),
            PageItem("RetainerPage1", 4, 5114, 10),
            PageItem("RetainerPage1", 5, 5115, 10),
        };
        var movedAt = T0.AddSeconds(75);
        var moved = merger.Merge(
            retainers,
            new RetainerReadCandidate("1001", "Kitaret", 1, kitaretAfterEntrust),
            playerAfterEntrust,
            movedAt);

        Assert.True(moved.Changed);
        Assert.False(moved.Stale);
        Assert.Equal(movedAt.ToString("o"), retainers["1001"].SeenAt);
        Assert.Equal(6, retainers["1001"].Items.Count);
        Assert.Contains("after items moved", moved.LogMessage);
    }

    [Fact]
    public void Dismissal_closing_flush_saves_recent_entrust_and_forgets_confirmation()
    {
        var merger = new RetainerSnapshotMerger();
        var retainers = new Dictionary<string, RetainerRecord>();
        var playerBefore = new List<ItemEntry>
        {
            PageItem("Inventory1", 0, 5106, 30),
            PageItem("Inventory1", 1, 5111, 10),
            PageItem("Inventory1", 2, 5112, 10),
            PageItem("Inventory1", 3, 5113, 10),
            PageItem("Inventory1", 4, 5114, 10),
        };
        var kitaretBefore = new List<ItemEntry> { PageItem("RetainerPage1", 0, 5106, 20) };

        Assert.True(merger.Merge(retainers, new RetainerReadCandidate("1001", "Kitaret", 1, kitaretBefore), playerBefore, T0).Changed);

        // Player entrusts 4 stacks and dismisses Kitaret 10 seconds later (before the 30 s timer).
        var playerAfter = new List<ItemEntry> { PageItem("Inventory1", 0, 5106, 30) };
        var kitaretAfter = new List<ItemEntry>
        {
            PageItem("RetainerPage1", 0, 5106, 20),
            PageItem("RetainerPage1", 1, 5111, 10),
            PageItem("RetainerPage1", 2, 5112, 10),
            PageItem("RetainerPage1", 3, 5113, 10),
            PageItem("RetainerPage1", 4, 5114, 10),
        };
        var flushAt = T0.AddSeconds(10);
        var flushed = merger.Merge(
            retainers,
            new RetainerReadCandidate("1001", "Kitaret", 1, kitaretAfter),
            playerAfter,
            flushAt,
            closingFlush: true);

        Assert.True(flushed.Changed);
        Assert.Equal(flushAt.ToString("o"), retainers["1001"].SeenAt);
        Assert.Equal(5, retainers["1001"].Items.Count);
        Assert.Null(merger.ConfirmedRetainerId);

        // A second closing flush for a now-unconfirmed retainer is a no-op.
        var duplicate = merger.Merge(
            retainers,
            new RetainerReadCandidate("1001", "Kitaret", 1, kitaretAfter),
            playerAfter,
            T0.AddMinutes(5),
            closingFlush: true);
        Assert.False(duplicate.Changed);
        Assert.Equal(flushAt.ToString("o"), retainers["1001"].SeenAt);
    }

    [Fact]
    public void Market_price_edit_while_open_updates_record_and_seenAt()
    {
        var merger = new RetainerSnapshotMerger();
        var retainers = new Dictionary<string, RetainerRecord>();
        var playerBags = new List<ItemEntry>();
        var initial = new List<ItemEntry>
        {
            PageItem("RetainerPage1", 0, 5106, 20),
            MarketItem(0, 5111, 10, 500),
        };

        Assert.True(merger.Merge(retainers, new RetainerReadCandidate("1001", "Kitaret", 1, initial), playerBags, T0).Changed);

        var repriced = new List<ItemEntry>
        {
            PageItem("RetainerPage1", 0, 5106, 20),
            MarketItem(0, 5111, 10, 450),
        };
        var editAt = T0.AddSeconds(30);
        var updated = merger.Merge(retainers, new RetainerReadCandidate("1001", "Kitaret", 1, repriced), playerBags, editAt);

        Assert.True(updated.Changed);
        Assert.Equal(editAt.ToString("o"), retainers["1001"].SeenAt);
        Assert.Equal(450ul, retainers["1001"].Items.Single(i => i.Container == "RetainerMarket").Price);
    }

    [Fact]
    public void Existing_inventory_safeguards_reject_stale_copies_shared_containers_and_loading_gaps()
    {
        var merger = new RetainerSnapshotMerger();
        var playerBags = new List<ItemEntry>();
        var ironkeeperItems = new List<ItemEntry>
        {
            PageItem("RetainerPage1", 0, 5106, 20),
            PageItem("RetainerPage7", 0, 5111, 10),
            PageItem("RetainerPage7", 1, 5112, 10),
            PageItem("RetainerPage7", 2, 5113, 10),
            GilItem(250_000),
        };
        var retainers = new Dictionary<string, RetainerRecord>
        {
            ["1002"] = new()
            {
                Name = "Ironkeeper",
                SeenAt = T0.AddHours(-2).ToString("o"),
                ClassJob = "MIN",
                Level = 100,
                Gil = 250_000,
                Items = ironkeeperItems,
            },
        };

        // 1. Exact copy of Ironkeeper's items when switching to Quill'keeper -> rejected as stale.
        var copyAttempt = merger.Merge(
            retainers,
            new RetainerReadCandidate("1003", "Quill'keeper", 4, new List<ItemEntry>(ironkeeperItems)),
            playerBags,
            T0);
        Assert.False(copyAttempt.Changed);
        Assert.True(copyAttempt.Stale);
        Assert.Equal(RetainerMergeLogLevel.Warning, copyAttempt.LogLevel);
        Assert.DoesNotContain("1003", retainers);

        // 2. Half-loaded Quill'keeper: page 1 is hers, but page 7 (>=3 items) and gil are still Ironkeeper's.
        var halfLoaded = new List<ItemEntry>
        {
            PageItem("RetainerPage1", 0, 5361, 12),
            PageItem("RetainerPage7", 0, 5111, 10),
            PageItem("RetainerPage7", 1, 5112, 10),
            PageItem("RetainerPage7", 2, 5113, 10),
            GilItem(250_000),
        };
        var sharedAttempt = merger.Merge(
            retainers,
            new RetainerReadCandidate("1003", "Quill'keeper", 4, halfLoaded),
            playerBags,
            T0.AddSeconds(1));
        Assert.False(sharedAttempt.Changed);
        Assert.True(sharedAttempt.Stale);
        Assert.Contains("RetainerGil", sharedAttempt.LogMessage);
        Assert.Contains("RetainerPage7", sharedAttempt.LogMessage);

        // 3. First read count mismatch (3 items vs game count 4) -> rejected as stale.
        var partialCount = new List<ItemEntry>
        {
            PageItem("RetainerPage1", 0, 5361, 12),
            PageItem("RetainerPage1", 1, 5362, 5),
            PageItem("RetainerPage1", 2, 5363, 7),
        };
        var countOffAttempt = merger.Merge(
            retainers,
            new RetainerReadCandidate("1003", "Quill'keeper", 4, partialCount),
            playerBags,
            T0.AddSeconds(2));
        Assert.False(countOffAttempt.Changed);
        Assert.True(countOffAttempt.Stale);
        Assert.DoesNotContain("1003", retainers);

        // 4. Exact first read succeeds and establishes confirmation.
        var quillFull = new List<ItemEntry>
        {
            PageItem("RetainerPage1", 0, 5361, 12),
            PageItem("RetainerPage1", 1, 5362, 5),
            PageItem("RetainerPage1", 2, 5363, 7),
            PageItem("RetainerPage1", 3, 5364, 9),
        };
        var loaded = merger.Merge(
            retainers,
            new RetainerReadCandidate("1003", "Quill'keeper", 4, quillFull),
            playerBags,
            T0.AddSeconds(3));
        Assert.True(loaded.Changed);
        Assert.False(loaded.Stale);
        Assert.Equal(T0.AddSeconds(3).ToString("o"), retainers["1003"].SeenAt);

        // 5. Unmirrored jump of 5 (> 3) off game count -> rejected as loading.
        var unmirroredBigJump = new List<ItemEntry>(quillFull)
        {
            PageItem("RetainerPage1", 4, 5365, 1),
            PageItem("RetainerPage1", 5, 5366, 1),
            PageItem("RetainerPage1", 6, 5367, 1),
            PageItem("RetainerPage1", 7, 5368, 1),
            PageItem("RetainerPage1", 8, 5369, 1),
        };
        var loadingAttempt = merger.Merge(
            retainers,
            new RetainerReadCandidate("1003", "Quill'keeper", 4, unmirroredBigJump),
            playerBags,
            T0.AddSeconds(30));
        Assert.False(loadingAttempt.Changed);
        Assert.True(loadingAttempt.Stale);
        Assert.Equal(T0.AddSeconds(3).ToString("o"), retainers["1003"].SeenAt);

        // 6. Small unmirrored gap <= 3 (e.g., item discarded or sold) saves with warning.
        var smallGap = quillFull.Take(3).ToList();
        var smallGapResult = merger.Merge(
            retainers,
            new RetainerReadCandidate("1003", "Quill'keeper", 4, smallGap),
            playerBags,
            T0.AddSeconds(60));
        Assert.True(smallGapResult.Changed);
        Assert.False(smallGapResult.Stale);
        Assert.Equal(RetainerMergeLogLevel.Warning, smallGapResult.LogLevel);
        Assert.Equal(T0.AddSeconds(60).ToString("o"), retainers["1003"].SeenAt);

        // 7. Preserves existing retainer metadata when replacing an existing record.
        merger.ForgetConfirmed();
        var ironReloaded = merger.Merge(
            retainers,
            new RetainerReadCandidate("1002", "Ironkeeper", 4, ironkeeperItems),
            playerBags,
            T0.AddMinutes(5));
        Assert.True(ironReloaded.Changed);
        Assert.Equal("MIN", retainers["1002"].ClassJob);
        Assert.Equal(100, retainers["1002"].Level);
        Assert.Equal(250_000ul, retainers["1002"].Gil);
    }

    [Fact]
    public void Plugin_reload_away_from_bell_stays_closed_while_reload_mid_retainer_opens_immediately()
    {
        var awayReload = new RetainerBellSession();
        Assert.False(awayReload.Observe(occupiedSummoningBell: false, retainerListVisible: false, T0).IsRetainerOpen);

        var openReload = new RetainerBellSession();
        Assert.True(openReload.Observe(occupiedSummoningBell: true, retainerListVisible: false, T0).IsRetainerOpen);
        Assert.True(openReload.Observe(occupiedSummoningBell: true, retainerListVisible: true, T0.AddSeconds(5)).ClosedRetainer);
        Assert.False(openReload.IsRetainerOpen);
    }

    [Fact]
    public void ClearRetainer_resets_only_retainers_and_preserves_saddlebag()
    {
        var opens = new TransientOpens();
        Assert.True(opens.Observe("retainer:1001"));
        Assert.False(opens.Observe("retainer:1001"));

        opens.ClearRetainer();
        Assert.True(opens.Observe("retainer:1001"));

        Assert.False(opens.Observe("saddlebag")); // held one poll after retainer
        Assert.True(opens.Observe("saddlebag"));
        opens.ClearRetainer();
        Assert.False(opens.Observe("saddlebag"));
    }
}
