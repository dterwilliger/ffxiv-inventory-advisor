namespace InventoryAdvisor;

internal enum LookAnswer
{
    None,
    Yes,
    No,
}

internal readonly record struct TodoItemView(
    bool IsKept,
    LookAnswer CurrentLook,
    bool ShowLookChoices)
{
    public bool CanChooseYes => this.CurrentLook != LookAnswer.Yes;

    public bool CanChooseNo => this.CurrentLook != LookAnswer.No;

    public bool ShowClearLook => this.CurrentLook != LookAnswer.None;
}

internal static class TodoItemChoices
{
    public static TodoItemView Describe(
        VerdictEntry entry,
        IReadOnlySet<uint>? kept,
        IReadOnlySet<uint>? glamourYes,
        IReadOnlySet<uint>? glamourNo)
    {
        var isKept = kept?.Contains(entry.ItemId) == true;
        // Match bagmess.py: a "yes" answer wins if both lists ever contain the same item id.
        var look = glamourYes?.Contains(entry.ItemId) == true
            ? LookAnswer.Yes
            : glamourNo?.Contains(entry.ItemId) == true
                ? LookAnswer.No
                : LookAnswer.None;
        // Older verdicts.json files omit askLook; fall back to ASK and OUTFIT until refreshed.
        var showLook = (entry.AskLook ?? (entry.Action is "ASK" or "OUTFIT")) || look != LookAnswer.None;
        return new TodoItemView(isKept, look, showLook);
    }
}
