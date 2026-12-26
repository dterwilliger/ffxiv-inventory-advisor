using System.Text.Json;
using Xunit;

namespace InventoryAdvisor.Tests;

/// <summary>
/// Look choices remain editable in the To do list after a player answers Yes or No,
/// Clear answer invokes bagmess glamour forget, and plain summaries pass through unchanged.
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

        Assert.Equal(
            "nobody buys it: choose in Inventory Advisor (Yes recommends the glamour dresser, No recommends discarding, or Keep)",
            view.Reason);
        Assert.False(view.IsKept);
        Assert.Equal(LookAnswer.None, view.CurrentLook);
        Assert.True(view.ShowLookChoices);
        Assert.Equal("Want this look?", view.LookHeading);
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
        Assert.Equal("nobody buys it", discardView.Reason);
        Assert.True(discardView.ShowLookChoices);
        Assert.Equal(LookAnswer.No, discardView.CurrentLook);
        Assert.Equal("Want this look? (currently No)", discardView.LookHeading);
        Assert.True(discardView.CanChooseYes);
        Assert.False(discardView.CanChooseNo);
        Assert.True(discardView.ShowClearLook);

        var keptView = TodoItemChoices.Describe(keptEntry, kept: new HashSet<uint> { 20001 }, glamourYes: null, glamourNo: noSet);
        Assert.True(keptView.IsKept);
        Assert.Equal("You chose to keep this item.", keptView.Reason);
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

        Assert.Equal("you want its look", view.Reason);
        Assert.True(view.ShowLookChoices);
        Assert.Equal(LookAnswer.Yes, view.CurrentLook);
        Assert.Equal("Want this look? (currently Yes)", view.LookHeading);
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
        Assert.Equal([@"C:\plugin\advisor\advisor.py", "bagmess", "glamour", "forget", "20001"], psi.ArgumentList);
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
}
