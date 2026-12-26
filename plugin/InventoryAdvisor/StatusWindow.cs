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

/// <summary>The game's retainer list. Unlisted: an entry it has not filled in, so "all read" cannot be said.</summary>
internal sealed record RetainerRoster(int Count, IReadOnlyList<string> ToOpen, bool Unlisted);

/// <summary>What the status window shows, sampled while it draws.</summary>
internal sealed record PluginStatus(
    bool LoggedIn,
    DateTime? SavedAtUtc,
    int SavedItems,
    AdviceState Advice,
    int AdviceCount,
    DateTime? AdviceWrittenAtUtc,
    bool AdviceForAnotherCharacter,
    bool SaddlebagRead,
    RetainerRoster? Retainers,
    IReadOnlyList<string> SavedRetainers,
    DateTime? ArmoireSeenUtc,
    DateTime? DresserSeenUtc,
    bool ShowHoverAdvice,
    bool TriggersOn);

/// <summary>
/// The window behind Open and Settings in /xlplugins. It only shows what the plugin has read, plus the hover
/// advice switch; nothing in it acts on the game.
/// </summary>
internal sealed class StatusWindow : Window
{
    private const string AdviceCommand = @"python advisor\advisor.py verdicts";

    private readonly Func<PluginStatus> read;
    private readonly Action<bool> setHoverAdvice;

    public StatusWindow(Func<PluginStatus> read, Action<bool> setHoverAdvice)
        : base("Inventory Advisor###InventoryAdvisorStatus")
    {
        this.read = read;
        this.setHoverAdvice = setHoverAdvice;
        this.Size = new Vector2(480, 440);
        this.SizeCondition = ImGuiCond.FirstUseEver;
        this.SizeConstraints = new WindowSizeConstraints
        {
            MinimumSize = new Vector2(360, 240),
            MaximumSize = new Vector2(900, 900),
        };
    }

    public override void Draw()
    {
        var status = this.read();
        var now = DateTime.UtcNow;
        ImGui.PushTextWrapPos(0f);

        Heading("Your items");
        if (!status.LoggedIn)
            ImGui.TextUnformatted("Log in to a character to see your status.");
        else if (status.SavedAtUtc is { } saved)
            ImGui.TextUnformatted($"{status.SavedItems} items saved {Age(saved, now)}. They save again by themselves every 30 seconds.");
        else
            ImGui.TextUnformatted("Not saved yet; this takes up to 30 seconds after you log in.");

        Heading("Advice when you hover an item");
        var show = status.ShowHoverAdvice;
        if (ImGui.Checkbox("Show advice", ref show))
            this.setHoverAdvice(show);
        switch (status.Advice)
        {
            case AdviceState.Loaded when status.AdviceForAnotherCharacter:
                ImGui.TextUnformatted("The advice is for another character, so it is hidden. Make it again:");
                break;
            case AdviceState.Loaded:
                var made = status.AdviceWrittenAtUtc is { } written ? $", made {Age(written, now)}" : string.Empty;
                ImGui.TextUnformatted($"Advice for {status.AdviceCount} items{made}. Make it again after your items change:");
                break;
            case AdviceState.Broken:
                ImGui.TextUnformatted("The advice file cannot be read. Make it again:");
                break;
            default:
                ImGui.TextUnformatted("No advice yet. It is made outside the game by the advisor program (INSTALL.md, Get your advice):");
                break;
        }

        ImGui.TextUnformatted(AdviceCommand);
        ImGui.SameLine();
        if (ImGui.SmallButton("Copy"))
            ImGui.SetClipboardText(AdviceCommand);

        if (status.LoggedIn)
            DrawContainers(status, now);

        if (status.TriggersOn)
        {
            ImGui.Spacing();
            ImGui.TextUnformatted("Automation trigger files are on. \"/invadvisor triggers off\" turns them off.");
        }

        ImGui.PopTextWrapPos();
    }

    private static void DrawContainers(PluginStatus status, DateTime now)
    {
        Heading("Storage the plugin has seen");

        Line(status.SaddlebagRead, "Saddlebag", status.SaddlebagRead
            ? "read since you logged in"
            : "open it once since logging in (/saddlebag)");

        if (status.Retainers is { } roster)
        {
            var open = roster.ToOpen.Count > 0 ? $"open {string.Join(", ", roster.ToOpen)} at a summoning bell" : null;
            Line(open == null && !roster.Unlisted, "Retainers",
                open ?? (roster.Unlisted ? "use a summoning bell so the game lists them all"
                    : roster.Count == 0 ? "you have none"
                    : $"all {roster.Count} read"));
        }
        else
        {
            Line(false, "Retainers", status.SavedRetainers.Count == 0
                ? "use a summoning bell and open each one"
                : $"saved earlier, not checked for this character: {string.Join(", ", status.SavedRetainers)}. Use a summoning bell");
        }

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
