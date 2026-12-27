using System.Numerics;
using Dalamud.Bindings.ImGui;
using Dalamud.Interface.Windowing;

namespace InventoryAdvisor;

internal enum AdviceState
{
    Missing,
    Broken,
    Loaded,
}

/// <summary>What the window shows, sampled while it draws.</summary>
internal sealed record PluginStatus(
    bool LoggedIn,
    DateTime? SavedAtUtc,
    AdviceState Advice,
    IReadOnlyDictionary<string, VerdictEntry> Entries,
    IReadOnlyList<ReadyRecipe> Recipes,
    IReadOnlyList<PlaceRow> Rows,
    int LowLine,
    IReadOnlySet<uint>? Kept,
    IReadOnlySet<uint>? GlamourYes,
    IReadOnlySet<uint>? GlamourNo,
    DateTime? AdviceWrittenAtUtc,
    string? AdviceAdvisorVersion,
    string PluginVersion,
    bool AdviceForAnotherCharacter,
    RefreshSnapshot Refresh,
    bool LookUpMarketPrices,
    bool ShowHoverAdvice,
    bool TriggersOn);

/// <summary>
/// The window behind Open and Settings in /xlplugins: the places items are kept with what is free
/// and safe to remove, then search, what waits on the player, ready recipes and settings. Nothing
/// in it acts on the game.
/// </summary>
internal sealed class StatusWindow : Window
{
    private static readonly Vector4 WarningColor = new(1.0f, 0.72f, 0.35f, 1.0f);
    private static readonly Vector4 SafeColor = new(0.5f, 0.91f, 0.65f, 1.0f);
    private static readonly Vector4 LitColor = new(0.55f, 0.17f, 0.21f, 1.0f);

    /// <summary>A search this broad is still being typed.</summary>
    private const int MostFound = 50;

    private string search = string.Empty;
    private readonly Func<PluginStatus> read;
    private readonly Action<bool> setHoverAdvice;
    private readonly Action<bool> setLookUpMarketPrices;
    private readonly Action requestRefresh;
    private readonly Action<VerdictEntry, AdviceChoice> answer;

    public StatusWindow(
        Func<PluginStatus> read,
        Action<bool> setHoverAdvice,
        Action<bool> setLookUpMarketPrices,
        Action requestRefresh,
        Action<VerdictEntry, AdviceChoice> answer)
        : base("Inventory Advisor###InventoryAdvisorStatus")
    {
        this.answer = answer;
        this.read = read;
        this.setHoverAdvice = setHoverAdvice;
        this.setLookUpMarketPrices = setLookUpMarketPrices;
        this.requestRefresh = requestRefresh;
        this.Size = new Vector2(420, 480);
        this.SizeCondition = ImGuiCond.FirstUseEver;
        this.SizeConstraints = new WindowSizeConstraints
        {
            MinimumSize = new Vector2(340, 260),
            MaximumSize = new Vector2(900, 900),
        };
    }

    public override void Draw()
    {
        var status = this.read();
        ImGui.PushTextWrapPos(0f);
        this.DrawTop(status);
        if (status.LoggedIn)
        {
            var busy = status.Refresh.Phase == RefreshPhase.Running || status.SavedAtUtc == null;
            var shown = status.Advice == AdviceState.Loaded && !status.AdviceForAnotherCharacter;
            var filter = this.search.Trim();
            if (filter.Length == 0 || !shown)
                this.DrawRows(status, busy);
            if (shown)
            {
                ImGui.Spacing();
                ImGui.SetNextItemWidth(-1);
                ImGui.InputTextWithHint("##find", "Find an item", ref this.search, 100);
                if (filter.Length > 0)
                    this.DrawFound(status, filter, busy);
                this.DrawYourCall(status, busy);
                DrawRecipes(status);
            }
        }

        this.DrawSettings(status);
        if (status.TriggersOn)
            ImGui.TextUnformatted("Automation trigger files are on. \"/invadvisor triggers off\" turns them off.");
        ImGui.PopTextWrapPos();
    }

    private void DrawTop(PluginStatus status)
    {
        var now = DateTime.UtcNow;
        var refreshing = status.Refresh.Phase == RefreshPhase.Running;
        var elapsed = status.Refresh.StartedAtUtc is { } started
            ? Math.Max(0, (int)(now - started).TotalSeconds)
            : 0;
        ImGui.BeginDisabled(refreshing || !status.LoggedIn);
        if (ImGui.Button(refreshing ? $"Refreshing {elapsed}s###refresh" : "Refresh###refresh"))
            this.requestRefresh();
        ImGui.EndDisabled();

        if (!status.LoggedIn)
        {
            ImGui.SameLine();
            ImGui.TextDisabled("Log in first");
            return;
        }

        if (status.Advice == AdviceState.Loaded && status.AdviceWrittenAtUtc is { } written)
        {
            ImGui.SameLine();
            ImGui.TextDisabled(RetainerStatusText.FormatAge(written, now) ?? string.Empty);
        }

        if (status.SavedAtUtc == null)
            ImGui.TextUnformatted("Reading your bags...");
        if (status.Refresh.Phase == RefreshPhase.Failed
            || status.Refresh.Phase == RefreshPhase.Succeeded && status.Refresh.HasWarning)
            ImGui.TextColored(WarningColor, status.Refresh.Message);

        if (status.Advice == AdviceState.Broken)
            ImGui.TextColored(WarningColor, "Cannot read the advice. Refresh.");
        else if (status.Advice == AdviceState.Loaded && status.AdviceForAnotherCharacter)
            ImGui.TextColored(WarningColor, "For another character. Refresh.");
        else if (status.Advice == AdviceState.Loaded
                 && AdvisorRefreshRunner.FormatVersionMismatch(status.AdviceAdvisorVersion, status.PluginVersion) is { } mismatch)
            ImGui.TextColored(WarningColor, mismatch);
    }

    private static string FreeText(PlaceRow row) => row.Place.Free is { } free ? $"{free} free" : string.Empty;

    /// <summary>What can go from the place, or why its slots are not known.</summary>
    private static (string Text, Vector4? Color) RestText(PlaceRow row) =>
        row.Place.Free is null ? (row.Place.Hint ?? string.Empty, WarningColor)
        : row.Safe.Count > 0 ? ($"{row.Safe.Count} safe", SafeColor)
        : row.Move.Count > 0 ? ($"{row.Move.Count} to move", null)
        : (string.Empty, null);

    private void DrawRows(PluginStatus status, bool busy)
    {
        var now = DateTime.UtcNow;
        var font = ImGui.GetFontSize();
        var padding = ImGui.GetStyle().FramePadding;
        ImGui.Spacing();
        var right = ImGui.GetContentRegionMax().X - ImGui.GetStyle().ItemSpacing.X;
        var counted = status.Rows.Where(r => r.Place.Free is not null).ToList();
        var freeWidth = counted.Select(r => ImGui.CalcTextSize(FreeText(r)).X).DefaultIfEmpty().Max();
        var restWidth = counted.Select(r => ImGui.CalcTextSize(RestText(r).Text).X).DefaultIfEmpty().Max();
        foreach (var row in status.Rows)
        {
            var place = row.Place;
            var opens = row.Safe.Count > 0 || row.Move.Count > 0;
            var age = place.ReadAtUtc is { } seen && now - seen > TimeSpan.FromDays(1)
                ? $"  ({RetainerStatusText.FormatAge(seen, now)})"
                : string.Empty;
            var name = place.Name + age;
            var rest = RestText(row);
            // A header's name starts after its arrow; a row that does not open has none.
            var nameEnd = ImGui.GetCursorPosX() + (opens ? font + (3 * padding.X) : 0) + ImGui.CalcTextSize(name).X;
            var hintAt = right - ImGui.CalcTextSize(rest.Text).X;
            var columns = place.Free is null
                ? new CountColumns(0, hintAt, Under: !RowLayout.FitsBeside(nameEnd, hintAt, gap: font))
                : RowLayout.Counts(nameEnd, right, freeWidth, restWidth, gap: font);
            var top = ImGui.GetCursorPosY() + padding.Y + (columns.Under ? ImGui.GetTextLineHeight() : 0);
            var open = ImGui.CollapsingHeader(
                $"{name}{(columns.Under ? "\n " : string.Empty)}###place-{place.Name}",
                opens ? ImGuiTreeNodeFlags.None : ImGuiTreeNodeFlags.Leaf);

            var below = ImGui.GetCursorPos();
            DrawAt(columns.Free, top, FreeText(row), place.Free <= status.LowLine ? WarningColor : null);
            DrawAt(columns.Rest, top, rest.Text, rest.Color);
            ImGui.SetCursorPos(below);

            if (!open || !opens)
                continue;

            ImGui.PushID(place.Name);
            ImGui.BeginDisabled(busy);
            ImGui.Indent();
            foreach (var item in row.Safe)
                this.DrawPlaced(status, item);
            if (row.Move.Count > 0)
            {
                ImGui.TextDisabled("To move");
                foreach (var item in row.Move)
                    this.DrawPlaced(status, item);
            }

            ImGui.Unindent();
            ImGui.EndDisabled();
            ImGui.PopID();
        }
    }

    private static void DrawAt(float x, float y, string text, Vector4? color)
    {
        if (text.Length == 0)
            return;
        ImGui.SetCursorPos(new Vector2(x, y));
        if (color is { } tint)
            ImGui.TextColored(tint, text);
        else
            ImGui.TextUnformatted(text);
    }

    private void DrawPlaced(PluginStatus status, PlacedItem item)
    {
        ImGui.PushID($"{item.Held.Container}:{item.Held.Slot}");
        this.DrawItem(status, item.Entry, item.Held.Quantity, item.Position, item.Reason);
        ImGui.PopID();
    }

    /// <summary>Name, position and the answers the item takes; pointing at it shows the reason.</summary>
    private void DrawItem(PluginStatus status, VerdictEntry entry, int quantity, string at, string reason)
    {
        var view = TodoItemChoices.Describe(entry, status.Kept, status.GlamourYes, status.GlamourNo);
        var name = (entry.Hq ? $"{entry.Name} HQ" : entry.Name) + (quantity > 1 ? $" x {quantity}" : string.Empty);
        var keep = view.IsKept ? "Stop keeping" : "Keep";
        var keepAt = ImGui.GetContentRegionMax().X - ImGui.CalcTextSize(keep).X - (2 * ImGui.GetStyle().FramePadding.X);
        var spacing = ImGui.GetStyle().ItemSpacing.X;
        var right = keepAt - spacing;
        var width = ImGui.CalcTextSize(at).X;
        // The position stands beside the name where both fit on one line, else under it.
        var beside = at.Length > 0
                     && RowLayout.FitsBeside(ImGui.GetCursorPosX() + ImGui.CalcTextSize(name).X, right - width, spacing);
        ImGui.BeginGroup();
        ImGui.PushTextWrapPos(beside ? right - width - spacing : right);
        ImGui.TextUnformatted(name);
        ImGui.PopTextWrapPos();
        if (at.Length > 0)
        {
            // Inside a group SameLine's offset counts from the group, so the column is set by hand.
            if (beside)
            {
                ImGui.SameLine();
                ImGui.SetCursorPosX(right - width);
            }

            ImGui.PushTextWrapPos(beside ? -1f : right);
            ImGui.TextDisabled(at);
            ImGui.PopTextWrapPos();
        }

        ImGui.EndGroup();
        if (ImGui.IsItemHovered(ImGuiHoveredFlags.AllowWhenDisabled))
            ImGui.SetTooltip(reason);
        ImGui.SameLine(keepAt);
        if (ImGui.SmallButton(keep))
            this.answer(entry, view.IsKept ? AdviceChoice.StopKeeping : AdviceChoice.Keep);

        if (!view.ShowLookChoices)
            return;
        ImGui.TextUnformatted("Want this look?");
        ImGui.SameLine();
        if (Choice("Yes", view.CurrentLook == LookAnswer.Yes))
            this.answer(entry, AdviceChoice.Yes);
        ImGui.SameLine();
        if (Choice("No", view.CurrentLook == LookAnswer.No))
            this.answer(entry, AdviceChoice.No);
        if (view.ShowClearLook)
        {
            ImGui.SameLine();
            if (ImGui.SmallButton("Undo"))
                this.answer(entry, AdviceChoice.ClearLook);
        }
    }

    /// <summary>The given answer stays lit; pressing it again changes nothing.</summary>
    private static bool Choice(string label, bool lit)
    {
        if (lit)
            ImGui.PushStyleColor(ImGuiCol.Button, LitColor);
        var pressed = ImGui.SmallButton(label);
        if (lit)
            ImGui.PopStyleColor();
        return pressed && !lit;
    }

    private void DrawEntries(PluginStatus status, IReadOnlyList<VerdictEntry> entries, bool busy)
    {
        ImGui.BeginDisabled(busy);
        ImGui.Indent();
        foreach (var entry in entries)
        {
            ImGui.PushID(Places.Key(entry.ItemId, entry.Hq));
            this.DrawItem(status, entry, entry.Quantity, Places.Where(entry), Places.Reason(entry));
            ImGui.PopID();
        }

        ImGui.Unindent();
        ImGui.EndDisabled();
    }

    private void DrawFound(PluginStatus status, string filter, bool busy)
    {
        var found = Places.Find(status.Entries.Values, filter).Take(MostFound).ToList();
        if (found.Count == 0)
            ImGui.TextUnformatted("Not found");
        ImGui.PushID("found");
        this.DrawEntries(status, found, busy);
        ImGui.PopID();
    }

    private void DrawYourCall(PluginStatus status, bool busy)
    {
        var calls = Places.YourCall(status.Entries.Values).ToList();
        if (!ImGui.CollapsingHeader($"Your call ({calls.Count})###calls"))
            return;
        ImGui.PushID("calls");
        this.DrawEntries(status, calls, busy);
        ImGui.PopID();
    }

    private static void DrawRecipes(PluginStatus status)
    {
        if (!ImGui.CollapsingHeader($"Recipes ready ({status.Recipes.Count})###recipes"))
            return;
        ImGui.Indent();
        foreach (var recipe in status.Recipes)
        {
            ImGui.TextUnformatted($"{recipe.Name}  {recipe.Job} {recipe.Level}");
            ImGui.TextDisabled(string.Join(", ", recipe.Needs.Select(NeedText)));
            if (recipe.TooLow.Length > 0)
                ImGui.TextColored(WarningColor, recipe.TooLow);
        }

        ImGui.Unindent();
    }

    private static string NeedText(RecipeNeed need)
    {
        var text = $"{need.Quantity} {need.Item}";
        if (need.Make)
            return text + " (make first)";
        return need.From is { } from ? $"{text} from {from}" : text;
    }

    private void DrawSettings(PluginStatus status)
    {
        if (!ImGui.CollapsingHeader("Settings"))
            return;
        var show = status.ShowHoverAdvice;
        if (ImGui.Checkbox("Show advice on hover", ref show))
            this.setHoverAdvice(show);

        var market = status.LookUpMarketPrices;
        if (ImGui.Checkbox("Market prices", ref market))
            this.setLookUpMarketPrices(market);
        ImGui.TextDisabled("Sends item numbers and your world to Universalis, never your name.");
    }
}
