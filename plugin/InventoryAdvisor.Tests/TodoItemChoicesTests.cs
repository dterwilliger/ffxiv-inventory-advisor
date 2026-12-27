using System.Text.Json;
using Xunit;

namespace InventoryAdvisor.Tests;

/// <summary>
/// Look choices remain editable in the window after a player answers Yes or No,
/// and Undo invokes bagmess glamour forget.
/// </summary>
public sealed class TodoItemChoicesTests : IDisposable
{
    private readonly string root = Directory.CreateTempSubdirectory("todo-choices-test-").FullName;

    public void Dispose() => Directory.Delete(this.root, recursive: true);

    [Fact]
    public void Unanswered_ask_gear_offers_yes_and_no_without_clear_answer()
    {
        var entry = new VerdictEntry
        {
            ItemId = 20001,
            Name = "Beast Herder's Hand Axe",
            Action = "ASK",
            Summary = "ASK: nobody buys it: choose in Inventory Advisor (Yes recommends the glamour dresser, No recommends discarding, or Keep)",
        };

        var view = TodoItemChoices.Describe(entry, kept: null, glamourYes: null, glamourNo: null);

        Assert.False(view.IsKept);
        Assert.Equal(LookAnswer.None, view.CurrentLook);
        Assert.True(view.ShowLookChoices);
        Assert.True(view.CanChooseYes);
        Assert.True(view.CanChooseNo);
        Assert.False(view.ShowClearLook);
    }

    [Fact]
    public void Gear_answered_no_keeps_look_controls_visible_under_discard_and_keep()
    {
        var discardEntry = new VerdictEntry
        {
            ItemId = 20001,
            Name = "Beast Herder's Hand Axe",
            Action = "DISCARD",
            Summary = "DISCARD: nobody buys it",
        };
        var keptEntry = new VerdictEntry
        {
            ItemId = 20001,
            Name = "Beast Herder's Hand Axe",
            Action = "KEEP",
            Summary = "KEEP: You chose to keep this item.",
        };
        var noSet = new HashSet<uint> { 20001 };

        var discardView = TodoItemChoices.Describe(discardEntry, kept: null, glamourYes: null, glamourNo: noSet);
        Assert.True(discardView.ShowLookChoices);
        Assert.Equal(LookAnswer.No, discardView.CurrentLook);
        Assert.True(discardView.CanChooseYes);
        Assert.False(discardView.CanChooseNo);
        Assert.True(discardView.ShowClearLook);

        var keptView = TodoItemChoices.Describe(keptEntry, kept: new HashSet<uint> { 20001 }, glamourYes: null, glamourNo: noSet);
        Assert.True(keptView.IsKept);
        Assert.True(keptView.ShowLookChoices);
        Assert.Equal(LookAnswer.No, keptView.CurrentLook);
        Assert.True(keptView.CanChooseYes);
        Assert.False(keptView.CanChooseNo);
        Assert.True(keptView.ShowClearLook);
    }

    [Fact]
    public void Gear_answered_yes_stays_editable_and_yes_wins_if_both_lists_match()
    {
        var entry = new VerdictEntry
        {
            ItemId = 20002,
            Name = "Ceremonial Helm",
            Action = "DRESSER",
            Summary = "DRESSER: you want its look",
        };

        var view = TodoItemChoices.Describe(
            entry,
            kept: null,
            glamourYes: new HashSet<uint> { 20002 },
            glamourNo: new HashSet<uint> { 20002 });

        Assert.True(view.ShowLookChoices);
        Assert.Equal(LookAnswer.Yes, view.CurrentLook);
        Assert.False(view.CanChooseYes);
        Assert.True(view.CanChooseNo);
        Assert.True(view.ShowClearLook);
    }

    [Fact]
    public void Unanswered_non_ask_items_do_not_show_look_controls()
    {
        var material = new VerdictEntry
        {
            ItemId = 5106,
            Name = "Copper Ore",
            Action = "LIST",
            Summary = "LIST: all 2 level-log recipes done; 300 gil (world)",
        };
        var greenGear = new VerdictEntry
        {
            ItemId = 20003,
            Name = "Old Helm",
            Action = "EXPERT",
            Summary = "EXPERT: green: 250 seals",
        };

        var matView = TodoItemChoices.Describe(material, kept: null, glamourYes: null, glamourNo: null);
        var gearView = TodoItemChoices.Describe(greenGear, kept: null, glamourYes: null, glamourNo: null);

        Assert.False(matView.ShowLookChoices);
        Assert.False(gearView.ShowLookChoices);
    }

    [Fact]
    public void ItemAnswer_maps_look_and_clear_choices_to_bagmess_commands()
    {
        Assert.Equal(["bagmess", "glamour", "yes", "20001"], new ItemAnswer(20001, Gear: true, AdviceChoice.Yes).Arguments());
        Assert.Equal(["bagmess", "glamour", "no", "20001"], new ItemAnswer(20001, Gear: true, AdviceChoice.No).Arguments());
        Assert.Equal(["bagmess", "glamour", "forget", "20001"], new ItemAnswer(20001, Gear: true, AdviceChoice.ClearLook).Arguments());
        Assert.Equal(["cleanup", "keep", "5106"], new ItemAnswer(5106, Gear: false, AdviceChoice.Keep).Arguments());
        Assert.Equal(["bagmess", "unkeep", "20001"], new ItemAnswer(20001, Gear: true, AdviceChoice.StopKeeping).Arguments());

        Assert.Throws<InvalidOperationException>(() => new ItemAnswer(5106, Gear: false, AdviceChoice.ClearLook).Arguments());

        var psi = AdvisorRefreshRunner.BuildStartInfo(
            @"C:\plugin\python\python.exe",
            @"C:\plugin\advisor\advisor.py",
            @"C:\cfg\state.json",
            @"C:\cfg\verdicts.json",
            lookUpMarketPrices: false,
            @"C:\plugin",
            new ItemAnswer(20001, Gear: true, AdviceChoice.ClearLook));
        // A button press is one run that saves the answer, then writes the advice.
        Assert.Equal(
            [@"C:\plugin\advisor\advisor.py", "verdicts", "--state", @"C:\cfg\state.json", "--out", @"C:\cfg\verdicts.json",
             "--no-market", "--answer", "bagmess", "glamour", "forget", "20001"],
            psi.ArgumentList);
    }

    [Fact]
    public void ReadAnswers_normalizes_null_glamour_lists_without_throwing()
    {
        var appData = Path.Combine(this.root, "Roaming");
        var home = Path.Combine(this.root, "Home");
        var advisorDir = Path.Combine(appData, "ffxiv-advisor");
        Directory.CreateDirectory(advisorDir);
        File.WriteAllText(Path.Combine(advisorDir, "glamour.json"), """{"yes":null,"no":[20001]}""");

        var state = new StateFile();
        var options = new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.CamelCase };
        state.ReadAnswers(options, (_, _) => Assert.Fail("valid glamour.json should not warn"), appData, home);

        Assert.NotNull(state.Glamour.Yes);
        Assert.Empty(state.Glamour.Yes);
        Assert.Equal([20001u], state.Glamour.No);
    }

    [Fact]
    public void Marked_keep_and_outfit_entries_show_yes_and_no_buttons()
    {
        var keepWithSpareAsk = new VerdictEntry
        {
            ItemId = 20010,
            Name = "Worn Tunic",
            Action = "KEEP",
            Summary = "2 copies differ. KEEP 1 (Equipped): wearing it | ASK 1 (Bags): nobody buys it: choose in Inventory Advisor (Yes recommends the glamour dresser, No recommends discarding, or Keep)",
            AskLook = true,
        };
        var outfit = new VerdictEntry
        {
            ItemId = 20011,
            Name = "Outfit Boots",
            Action = "OUTFIT",
            Summary = "OUTFIT: part of Fixture Outfit, not in the dresser yet, so its feet slot is empty: you have 1 of 5 pieces; register it in the glamour dresser",
            AskLook = true,
        };
        var legacyOutfit = new VerdictEntry
        {
            ItemId = 20012,
            Name = "Legacy Outfit Boots",
            Action = "OUTFIT",
            Summary = "OUTFIT: part of Fixture Outfit: its feet slot in the dresser is empty; add it",
            AskLook = null,
        };

        var keepView = TodoItemChoices.Describe(keepWithSpareAsk, kept: null, glamourYes: null, glamourNo: null);
        Assert.True(keepView.ShowLookChoices);
        Assert.True(keepView.CanChooseYes);
        Assert.True(keepView.CanChooseNo);
        Assert.False(keepView.ShowClearLook);

        var outfitView = TodoItemChoices.Describe(outfit, kept: null, glamourYes: null, glamourNo: null);
        Assert.True(outfitView.ShowLookChoices);
        Assert.True(outfitView.CanChooseYes);
        Assert.True(outfitView.CanChooseNo);
        Assert.False(outfitView.ShowClearLook);

        var outfitAnsweredYes = TodoItemChoices.Describe(outfit, kept: null, glamourYes: new HashSet<uint> { 20011 }, glamourNo: null);
        Assert.True(outfitAnsweredYes.ShowLookChoices);
        Assert.False(outfitAnsweredYes.CanChooseYes);
        Assert.True(outfitAnsweredYes.CanChooseNo);
        Assert.True(outfitAnsweredYes.ShowClearLook);

        var legacyOutfitView = TodoItemChoices.Describe(legacyOutfit, kept: null, glamourYes: null, glamourNo: null);
        Assert.True(legacyOutfitView.ShowLookChoices);
    }

    [Fact]
    public void Unmarked_ask_warnings_hide_look_buttons_unless_already_answered()
    {
        var unreadArmoire = new VerdictEntry
        {
            ItemId = 20013,
            Name = "Artifact Helm",
            Action = "ASK",
            Summary = "ASK: armoire not read: use the armoire at an inn once, then press Refresh advice",
            AskLook = false,
        };
        var notChecked = new VerdictEntry
        {
            ItemId = 20014,
            Name = "Dungeon Gloves",
            Action = "ASK",
            Summary = "NOT CHECKED (gear sets), do not get rid of it yet. EXPERT: green: 250 seals",
            AskLook = false,
        };

        Assert.False(TodoItemChoices.Describe(unreadArmoire, kept: null, glamourYes: null, glamourNo: null).ShowLookChoices);
        Assert.False(TodoItemChoices.Describe(notChecked, kept: null, glamourYes: null, glamourNo: null).ShowLookChoices);

        var answeredNotChecked = TodoItemChoices.Describe(notChecked, kept: null, glamourYes: null, glamourNo: new HashSet<uint> { 20014 });
        Assert.True(answeredNotChecked.ShowLookChoices);
        Assert.Equal(LookAnswer.No, answeredNotChecked.CurrentLook);
    }

    [Fact]
    public void VerdictsFile_deserializes_askLook_when_present_or_absent()
    {
        const string json = """
        {
          "version": 1,
          "writtenAt": "2026-12-26T20:00:00Z",
          "verdicts": {
            "20010:nq": { "itemId": 20010, "hq": false, "name": "Worn Tunic", "action": "KEEP", "summary": "2 copies differ.", "askLook": true },
            "20013:nq": { "itemId": 20013, "hq": false, "name": "Artifact Helm", "action": "ASK", "summary": "ASK: armoire not read", "askLook": false },
            "5106:nq": { "itemId": 5106, "hq": false, "name": "Copper Ore", "action": "LIST", "summary": "LIST: all done" }
          }
        }
        """;
        var options = new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.CamelCase, PropertyNameCaseInsensitive = true };
        var parsed = JsonSerializer.Deserialize<VerdictsFile>(json, options);

        Assert.NotNull(parsed?.Verdicts);
        Assert.True(parsed.Verdicts["20010:nq"].AskLook);
        Assert.False(parsed.Verdicts["20013:nq"].AskLook);
        Assert.Null(parsed.Verdicts["5106:nq"].AskLook);

        Assert.True(TodoItemChoices.Describe(parsed.Verdicts["20010:nq"], null, null, null).ShowLookChoices);
        Assert.False(TodoItemChoices.Describe(parsed.Verdicts["20013:nq"], null, null, null).ShowLookChoices);
        Assert.False(TodoItemChoices.Describe(parsed.Verdicts["5106:nq"], null, null, null).ShowLookChoices);
    }

    // TOF-74, approved plan: rows list only what can leave or move, and search reaches the rest.
    [Fact]
    public void Search_reaches_what_the_places_leave_out()
    {
        const string json = """
        {
          "version": 1,
          "writtenAt": "2026-12-26T20:00:00Z",
          "verdicts": {
            "5106:nq": { "itemId": 5106, "hq": false, "name": "Copper Ore", "action": "KEEP", "summary": "Keep: 1 recipe you have not made needs 1 of your 9.", "hoverOnly": true },
            "5825:nq": { "itemId": 5825, "hq": false, "name": "Allagan Silver Piece", "action": "KEEP", "summary": "Keep: You chose to keep this item." }
          }
        }
        """;
        var options = new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.CamelCase };
        var entries = JsonSerializer.Deserialize<VerdictsFile>(json, options)!.Verdicts!.Values;

        var place = new Place("Bags", 138,
            [new HeldStack("Inventory1", 0, 5106, false, 9), new HeldStack("Inventory1", 1, 5825, false, 99)]);
        var row = Places.Row(place, entries.ToDictionary(e => Places.Key(e.ItemId, e.Hq)), kept: null);

        Assert.Empty(row.Safe);
        Assert.Empty(row.Move);
        Assert.Equal(["Copper Ore"], Places.Find(entries, "copper").Select(e => e.Name));
    }

    // One keep decision (TOF-59): a report run on a synced state.json needs the kinds and amounts too.
    [Fact]
    public void ReadAnswers_copies_keep_kinds_and_amounts_into_the_snapshot()
    {
        var appData = Path.Combine(this.root, "Roaming");
        var advisorDir = Path.Combine(appData, "ffxiv-advisor");
        Directory.CreateDirectory(advisorDir);
        File.WriteAllText(
            Path.Combine(advisorDir, "keep.json"),
            """{"keep":[5106],"kinds":["topsoil"],"amounts":{"5825":{"stacks":3,"of":99}}}""");

        var state = new StateFile();
        var options = new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.CamelCase };
        state.ReadAnswers(options, (_, _) => Assert.Fail("valid keep.json should not warn"), appData, Path.Combine(this.root, "Home"));

        using var written = JsonDocument.Parse(JsonSerializer.Serialize(state, options));
        Assert.Equal(5106u, written.RootElement.GetProperty("keep")[0].GetUInt32());
        Assert.Equal("topsoil", written.RootElement.GetProperty("keepKinds")[0].GetString());
        Assert.Equal(3, written.RootElement.GetProperty("keepAmounts").GetProperty("5825").GetProperty("stacks").GetInt32());
    }
}
