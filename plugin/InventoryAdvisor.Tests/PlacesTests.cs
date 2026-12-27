using System.Text.Json;
using Xunit;

namespace InventoryAdvisor.Tests;

/// <summary>
/// TOF-74, approved plan, Window: rows count safe stacks and confirmed moves from what is held now and
/// the last advice, and one chat line speaks before the bags fill. Made-up items in verdicts.json's shape.
/// </summary>
public sealed class PlacesTests
{
    private const string Advice = """
    {
      "version": 1,
      "writtenAt": "2026-12-26T20:00:00Z",
      "verdicts": {
        "5106:nq": { "itemId": 5106, "hq": false, "name": "Copper Ore", "action": "LIST", "summary": "Sell", "line": "Safe to remove: every recipe made", "remove": "safe", "anyCopy": true,
          "stacks": [ { "container": "Inventory1", "slot": 0, "amount": 20, "decision": "safe", "at": "tab 1, 4" } ] },
        "101:nq": { "itemId": 101, "hq": false, "name": "Old Test Helm", "action": "ASK", "summary": "ASK", "line": "Stacks differ: see window", "remove": "ask", "askLook": true,
          "stacks": [ { "container": "Inventory1", "slot": 1, "amount": 1, "decision": "safe", "line": "Safe to remove: no job needs it" },
                      { "container": "Inventory1", "slot": 2, "amount": 1, "decision": "ask", "line": "Your call: want this look?" } ] },
        "5057:nq": { "itemId": 5057, "hq": false, "name": "Copper Ingot", "action": "KEEP", "summary": "Keep", "line": "Keep: recipes need 1 of 9", "remove": "keep",
          "stacks": [ { "container": "Inventory1", "slot": 3, "amount": 9, "decision": "move", "to": "Kitaret", "at": "tab 1, 9" },
                      { "container": "RetainerPage1", "slot": 0, "amount": 1, "decision": "keep", "retainer": "Kitaret" } ] }
      }
    }
    """;

    private static readonly Dictionary<string, VerdictEntry> Verdicts = JsonSerializer.Deserialize<VerdictsFile>(
        Advice, new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.CamelCase })!.Verdicts!;

    private static Place Bags(params HeldStack[] stacks) => new("Bags", Places.BagSlots - stacks.Length, stacks);

    private static HeldStack Bag(int slot, uint item, int quantity) => new("Inventory1", slot, item, false, quantity);

    [Fact]
    public void A_row_lists_safe_stacks_and_confirmed_moves_apart()
    {
        var row = Places.Row(Bags(Bag(0, 5106, 20), Bag(1, 101, 1), Bag(2, 101, 1), Bag(3, 5057, 9)), Verdicts, kept: null);

        Assert.Equal(
            [("Copper Ore", "tab 1, 4", "Safe to remove: every recipe made"), ("Old Test Helm", "", "Safe to remove: no job needs it")],
            row.Safe.Select(i => (i.Entry.Name, i.At, i.Reason)));
        Assert.Equal([("Copper Ingot", "tab 1, 9 to Kitaret")], row.Move.Select(i => (i.Entry.Name, i.Position)));
        Assert.Equal(["tab 1, 4", ""], row.Safe.Select(i => i.Position));
    }

    [Fact]
    public void A_move_from_a_place_without_saved_positions_says_only_where_it_goes()
    {
        var ring = new HeldStack("ArmoryRings", 0, 101, false, 1);

        Assert.Equal("to armoire", new PlacedItem(new VerdictEntry(), ring, At: "", To: "armoire", Reason: "").Position);
    }

    // Proof of the item covers any stack of it; copies decided one by one must still be where they were.
    [Fact]
    public void A_moved_or_split_stack_stays_safe_only_where_the_proof_covers_the_item()
    {
        var row = Places.Row(Bags(Bag(9, 5106, 7), Bag(10, 101, 1), Bag(11, 5057, 9)), Verdicts, kept: null);

        Assert.Equal(["Copper Ore"], row.Safe.Select(i => i.Entry.Name));
        Assert.Empty(row.Move);
    }

    [Fact]
    public void Counts_fall_as_items_leave_and_a_kept_item_is_not_counted()
    {
        Assert.Empty(Places.Row(Bags(), Verdicts, kept: null).Safe);
        Assert.Empty(Places.Row(Bags(Bag(0, 5106, 20)), Verdicts, new HashSet<uint> { 5106 }).Safe);
    }

    [Fact]
    public void A_retainers_slots_are_matched_by_the_retainers_name()
    {
        var stack = new HeldStack("RetainerPage1", 0, 101, false, 1);
        var verdicts = new Dictionary<string, VerdictEntry>
        {
            ["101:nq"] = new()
            {
                ItemId = 101,
                Name = "Old Test Helm",
                Stacks = [new() { Container = "RetainerPage1", Slot = 0, Amount = 1, Decision = "safe", Retainer = "Kitaret" }],
            },
        };

        Assert.Single(Places.Row(new Place("Kitaret", 174, [stack], "Kitaret"), verdicts, null).Safe);
        Assert.Empty(Places.Row(new Place("Ironkeeper", 174, [stack], "Ironkeeper"), verdicts, null).Safe);
    }

    [Fact]
    public void Market_listings_and_worn_gear_are_not_a_retainers_slots()
    {
        var kitaret = new KnownRetainer("Kitaret",
            [new("RetainerPage1", 0, 5106, false, 20), new("RetainerMarket", 0, 5106, false, 20), new("RetainerEquippedItems", 0, 5106, false, 1)],
            SeenAtUtc: null);

        var place = Assert.Single(Places.Retainers(listed: 1, [kitaret]));
        Assert.Equal(174, place.Free);
        Assert.Equal("RetainerPage1", Assert.Single(Places.Row(place, Verdicts, kept: null).Safe).Held.Container);
    }

    // TOF-74's game test: the list was in container order, which cannot be walked on screen.
    [Fact]
    public void A_rows_items_run_tab_by_tab_and_slot_by_slot()
    {
        var entry = new VerdictEntry { ItemId = 5106, Name = "Copper Ore" };
        entry.Stacks = new[] { "tab 4, 9", "tab 1, 29", "tab 1, 3" }
            .Select((at, slot) => new VerdictStack { Container = "Inventory1", Slot = slot, Amount = 1, Decision = "safe", At = at })
            .ToList();

        var row = Places.Row(Bags(Bag(0, 5106, 1), Bag(1, 5106, 1), Bag(2, 5106, 1)),
            new Dictionary<string, VerdictEntry> { ["5106:nq"] = entry }, kept: null);

        Assert.Equal(["tab 1, 3", "tab 1, 29", "tab 4, 9"], row.Safe.Select(i => i.At));
    }

    [Fact]
    public void Several_stacks_name_their_places_instead_of_every_slot()
    {
        var entry = new VerdictEntry
        {
            Stacks =
            [
                new() { Container = "Inventory1", At = "tab 2, 8" },
                new() { Container = "SaddleBag1", At = "left, 5" },
                new() { Container = "SaddleBag1", At = "left, 6" },
            ],
        };

        Assert.Equal("3 stacks: Bags, Saddlebag", Places.Where(entry));
    }

    [Fact]
    public void Your_call_holds_every_item_that_waits_on_an_answer()
    {
        // Stored gear has no stacks, and a spare copy can ask about its look while the item itself is kept.
        VerdictEntry[] entries =
        [
            .. Verdicts.Values,
            new() { Name = "Stored Helm", Remove = "ask" },
            new() { Name = "Worn Tunic", Remove = "keep", AskLook = true },
        ];

        Assert.Equal(["Old Test Helm", "Stored Helm", "Worn Tunic"], Places.YourCall(entries).Select(e => e.Name));
    }

    [Fact]
    public void Storage_has_a_row_only_when_never_opened_or_not_for_a_week()
    {
        var now = new DateTime(2026, 12, 26, 12, 0, 0, DateTimeKind.Utc);

        Assert.Equal("open it once", Places.Storage("Glamour dresser", "open it once", null, now)!.Hint);
        Assert.Null(Places.Storage("Armoire", "", now.AddDays(-6), now));
        Assert.Equal("opened 8d ago", Places.Storage("Armoire", "", now.AddDays(-8), now)!.Hint);
    }

    [Fact]
    public void An_unread_saddlebag_has_no_count_and_a_bought_second_one_adds_its_slots()
    {
        HeldStack[] one = [new("SaddleBag1", 0, 5106, false, 1)];

        Assert.Equal((null, "open it once: /saddlebag"), (Places.Saddlebag(false, []).Free, Places.Saddlebag(false, []).Hint));
        Assert.Equal(69, Places.Saddlebag(true, one).Free);
        Assert.Equal(138, Places.Saddlebag(true, [.. one, new("PremiumSaddleBag1", 0, 5106, false, 1)]).Free);
    }

    [Theory]
    [InlineData(0, 4)]
    [InlineData(1, 4)]
    [InlineData(3, 6)]
    public void The_line_is_two_slots_per_retainer_and_never_below_four(int retainers, int slots)
    {
        var warning = new LowBagWarning();

        Assert.Null(warning.Observe(slots + 1, retainers, safe: 0, move: 0));
        Assert.Equal($"{slots} bag slots left.", warning.Observe(slots, retainers, safe: 0, move: 0));
    }

    [Fact]
    public void The_line_speaks_again_only_after_the_bags_went_above_it()
    {
        var warning = new LowBagWarning();

        Assert.Equal("6 bag slots left, 31 safe to remove.", warning.Observe(6, 3, safe: 31, move: 4));
        Assert.Null(warning.Observe(2, 3, safe: 31, move: 4));
        Assert.Null(warning.Observe(7, 3, safe: 31, move: 4));
        Assert.Equal("1 bag slot left, 4 can move.", warning.Observe(1, 3, safe: 0, move: 4));
    }

    [Fact]
    public void The_refresh_line_gives_free_bag_slots_and_safe_stacks()
    {
        Assert.Equal("14 bag slots free, 31 safe to remove.", LowBagWarning.Refreshed(null, 14, 31));
        Assert.Equal("Refreshed without prices. 14 bag slots free, 0 safe to remove.",
            LowBagWarning.Refreshed("Refreshed without prices.", 14, 0));
    }
}
