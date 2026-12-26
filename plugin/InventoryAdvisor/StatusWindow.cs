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

/// <summary>What the status window shows, sampled while it draws.</summary>
internal sealed record PluginStatus(
    bool LoggedIn,
    DateTime? SavedAtUtc,
    int SavedItems,
    AdviceState Advice,
    int AdviceCount,
    IReadOnlyList<IGrouping<string, VerdictEntry>> Groups,
    IReadOnlySet<uint>? Kept,
    IReadOnlySet<uint>? GlamourYes,
    IReadOnlySet<uint>? GlamourNo,
    DateTime? AdviceWrittenAtUtc,
    string? AdviceAdvisorVersion,
    string PluginVersion,
    bool AdviceForAnotherCharacter,
    RefreshSnapshot Refresh,
    bool LookUpMarketPrices,
    bool SaddlebagRead,
    RetainerRoster? Retainers,
    IReadOnlyList<SavedRetainerInfo> SavedRetainers,
    DateTime? ArmoireSeenUtc,
    DateTime? DresserSeenUtc,
    bool ShowHoverAdvice,
    bool TriggersOn);

/// <summary>
/// The window behind Open and Settings in /xlplugins. It shows what the plugin has read,
/// lets the player refresh advice with the packed read-only advisor, and toggles hover advice
/// and market price lookups; nothing in it acts on the game.
/// </summary>
internal sealed class StatusWindow : Window
{
    private static readonly Vector4 WarningColor = new(1.0f, 0.72f, 0.35f, 1.0f);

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
        this.Size = new Vector2(500, 500);
        this.SizeCondition = ImGuiCond.FirstUseEver;
        this.SizeConstraints = new WindowSizeConstraints
        {
            MinimumSize = new Vector2(380, 260),
            MaximumSize = new Vector2(900, 900),
        };
    }

    public override void Draw()
    {
        var status = this.read();
        var now = DateTime.UtcNow;
        ImGui.PushTextWrapPos(0f);

        if (status.Advice == AdviceState.Missing)
        {
            Heading("How to get advice");
            ImGui.TextUnformatted("1. Open your storage below (saddlebag, retainers, armoire, dresser).");
            ImGui.TextUnformatted("2. Press Refresh advice.");
            ImGui.TextUnformatted("3. Hover an item in your bags or retainers to see its advice.");
        }

        Heading("Advice when you hover an item");
        var refreshing = status.Refresh.Phase == RefreshPhase.Running;
        ImGui.BeginDisabled(refreshing || !status.LoggedIn);
        if (ImGui.Button(refreshing ? "Refreshing advice..." : "Refresh advice"))
            this.requestRefresh();
        ImGui.EndDisabled();

        if (!status.LoggedIn)
        {
            ImGui.TextDisabled("Log in to a character to refresh advice.");
        }
        else if (refreshing)
        {
            var elapsed = status.Refresh.StartedAtUtc is { } started
                ? Math.Max(0, (int)(now - started).TotalSeconds)
                : 0;
            ImGui.TextUnformatted($"Refreshing advice... ({elapsed}s). The first run downloads game data.");
        }
        else if (status.Refresh.Phase == RefreshPhase.Failed && !string.IsNullOrEmpty(status.Refresh.Message))
        {
            ImGui.TextColored(WarningColor, status.Refresh.Message);
        }
        else if (status.Refresh.Phase == RefreshPhase.Succeeded && status.Refresh.HasWarning && !string.IsNullOrEmpty(status.Refresh.Message))
        {
            ImGui.TextColored(WarningColor, status.Refresh.Message);
        }
        else if (status.Refresh.Phase == RefreshPhase.Succeeded && !string.IsNullOrEmpty(status.Refresh.Message))
        {
            var finished = status.Refresh.FinishedAtUtc is { } done ? $" ({Age(done, now)})" : string.Empty;
            ImGui.TextUnformatted($"{status.Refresh.Message}{finished}");
        }

        switch (status.Advice)
        {
            case AdviceState.Loaded when status.AdviceForAnotherCharacter:
                ImGui.TextColored(WarningColor, "The advice is for another character, so it is hidden. Press Refresh advice to update it.");
                break;
            case AdviceState.Loaded:
                var made = status.AdviceWrittenAtUtc is { } written ? $", made {Age(written, now)}" : string.Empty;
                ImGui.TextUnformatted($"Advice for {status.AdviceCount} items{made}.");
                var mismatch = AdvisorRefreshRunner.FormatVersionMismatch(status.AdviceAdvisorVersion, status.PluginVersion);
                if (mismatch != null)
                    ImGui.TextColored(WarningColor, mismatch);
                break;
            case AdviceState.Broken:
                ImGui.TextColored(WarningColor, "The advice file cannot be read. Press Refresh advice to make it again.");
                break;
            default:
                ImGui.TextUnformatted("No advice yet. Press Refresh advice when your storage is ready.");
                break;
        }

        var show = status.ShowHoverAdvice;
        if (ImGui.Checkbox("Show advice", ref show))
            this.setHoverAdvice(show);

        var market = status.LookUpMarketPrices;
        if (ImGui.Checkbox("Look up market prices", ref market))
            this.setLookUpMarketPrices(market);
        ImGui.TextDisabled("Refresh advice and answers below download game data from GitHub when needed; with market prices ticked, they also ask Universalis for prices (item numbers and your world name, not your character name).");

        if (status.LoggedIn && status.Advice == AdviceState.Loaded && !status.AdviceForAnotherCharacter)
            this.DrawList(status, refreshing);

        Heading("Your items");
        if (!status.LoggedIn)
            ImGui.TextUnformatted("Log in to a character to see your status.");
        else if (status.SavedAtUtc is { } saved)
            ImGui.TextUnformatted($"{status.SavedItems} items saved {Age(saved, now)}. They save again by themselves every 30 seconds.");
        else
            ImGui.TextUnformatted("Not saved yet; this takes up to 30 seconds after you log in.");

        if (status.LoggedIn)
            DrawContainers(status, now);

        if (status.TriggersOn)
        {
            ImGui.Spacing();
            ImGui.TextUnformatted("Automation trigger files are on. \"/invadvisor triggers off\" turns them off.");
        }

        ImGui.PopTextWrapPos();
    }

    private static string ActionName(string action) => action switch
    {
        "LIST" => "Sell on the market board",
        "VENDOR" => "Sell to a merchant",
        "DISCARD" => "Discard",
        "CRAFT" => "Use for crafting",
        "USE" => "Use this item",
        "KEEP" => "Keep",
        "ASK" => "Review before deciding",
        "EXPERT" => "Hand in for company seals",
        "DESYNTH" => "Desynthesize",
        "DRESSER" => "Put in the glamour dresser",
        "ARMOIRE" => "Put in the armoire",
        "RETRIEVE" => "Take out of storage",
        "STORED" => "Leave in storage",
        "OUTFIT" => "Save for an outfit",
        _ => action,
    };

    private void DrawList(PluginStatus status, bool refreshing)
    {
        Heading("To do");
        if (status.Groups.Count == 0)
        {
            ImGui.TextUnformatted("No item advice in this snapshot.");
            return;
        }

        ImGui.TextUnformatted("Open a group to see why. Answers apply to all copies and refresh advice. They never move or sell items.");
        ImGui.InputTextWithHint("##find", "Find an item", ref this.search, 100);
        var filter = this.search.Trim();
        var found = false;
        foreach (var group in status.Groups)
        {
            var entries = filter.Length == 0 ? group.AsEnumerable()
                : group.Where(e => e.Name.Contains(filter, StringComparison.OrdinalIgnoreCase)).ToArray();
            var count = entries.Count();
            if (count == 0)
                continue;
            found = true;
            if (!ImGui.CollapsingHeader($"{ActionName(group.Key)} ({count})###{group.Key}"))
                continue;

            ImGui.BeginDisabled(refreshing || status.SavedAtUtc == null);
            foreach (var entry in entries)
            {
                ImGui.PushID($"{entry.ItemId}:{entry.Hq}");
                var name = entry.Hq ? $"{entry.Name} (high quality)" : entry.Name;
                ImGui.TextUnformatted(entry.Quantity > 0 ? $"{name} x {entry.Quantity}" : name);
                if (entry.Where is { Count: > 0 })
                    ImGui.TextUnformatted(string.Join("; ", entry.Where));
                else
                    ImGui.TextUnformatted("Refresh advice to see how many and where.");
                var view = TodoItemChoices.Describe(entry, status.Kept, status.GlamourYes, status.GlamourNo);
                ImGui.TextUnformatted(view.Reason);
                if (ImGui.Button(view.IsKept ? "Stop keeping" : "Keep"))
                    this.answer(entry, view.IsKept ? AdviceChoice.StopKeeping : AdviceChoice.Keep);
                if (view.ShowLookChoices)
                {
                    ImGui.TextUnformatted(view.LookHeading);
                    ImGui.BeginDisabled(!view.CanChooseYes);
                    if (ImGui.Button("Yes"))
                        this.answer(entry, AdviceChoice.Yes);
                    ImGui.EndDisabled();
                    ImGui.SameLine();
                    ImGui.BeginDisabled(!view.CanChooseNo);
                    if (ImGui.Button("No"))
                        this.answer(entry, AdviceChoice.No);
                    ImGui.EndDisabled();
                    if (view.ShowClearLook)
                    {
                        ImGui.SameLine();
                        if (ImGui.Button("Clear answer"))
                            this.answer(entry, AdviceChoice.ClearLook);
                    }
                }
                ImGui.Separator();
                ImGui.PopID();
            }
            ImGui.EndDisabled();
        }
        if (!found)
            ImGui.TextUnformatted("No advice matches that name.");
    }

    private static void DrawContainers(PluginStatus status, DateTime now)
    {
        Heading("Storage the plugin has seen");

        Line(status.SaddlebagRead, "Saddlebag", status.SaddlebagRead
            ? "read since you logged in"
            : "open it once since logging in (/saddlebag)");

        var (retainersDone, retainersDetail) = RetainerStatusText.FormatLine(
            status.Retainers, status.SavedRetainers, now);
        Line(retainersDone, "Retainers", retainersDetail);

        Line(status.ArmoireSeenUtc != null, "Armoire", status.ArmoireSeenUtc is { } armoire
            ? $"read {Age(armoire, now)}"
            : "use the armoire at an inn once");
        Line(status.DresserSeenUtc != null, "Glamour dresser", status.DresserSeenUtc is { } dresser
            ? $"read {Age(dresser, now)}"
            : "open the glamour dresser once");
    }

    private static void Heading(string text)
    {
        ImGui.Spacing();
        ImGui.TextDisabled(text);
        ImGui.Separator();
    }

    private static void Line(bool done, string name, string detail) =>
        ImGui.TextUnformatted($"{(done ? "[ok]" : "[to do]")} {name}: {detail}");

    private static string Age(DateTime atUtc, DateTime nowUtc) => VerdictOverlay.FormatAge(atUtc, nowUtc) ?? string.Empty;
}
