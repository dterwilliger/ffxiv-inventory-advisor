using System.Globalization;
using System.Numerics;
using System.Text.Json;
using Dalamud.Bindings.ImGui;
using Dalamud.Plugin.Services;

namespace InventoryAdvisor;

/// <summary>Axis-aligned screen rectangle in ImGui viewport coordinates.</summary>
internal readonly record struct ScreenRect(float Left, float Top, float Right, float Bottom)
{
    public float Width => this.Right - this.Left;
    public float Height => this.Bottom - this.Top;

    public bool IsValid =>
        float.IsFinite(this.Left) && float.IsFinite(this.Top) &&
        float.IsFinite(this.Right) && float.IsFinite(this.Bottom) &&
        this.Width > 0f && this.Height > 0f;

    public bool Contains(Vector2 point, float margin = 0f) =>
        point.X >= this.Left - margin && point.X <= this.Right + margin &&
        point.Y >= this.Top - margin && point.Y <= this.Bottom + margin;
}

/// <summary>
/// Live screen-space cursor and selection geometry sampled when an item is hovered or selected.
/// Pure values with no game calls, so anchor selection and placement can be verified offline.
/// </summary>
internal readonly record struct HoverAnchorInput(
    Vector2 MousePos,
    ScreenRect? TooltipTargetRect,
    bool CursorVisible,
    ScreenRect? FocusNodeRect,
    ScreenRect? CursorAddonRect);

/// <summary>
/// Watches verdicts.json (parsing only when the file changes) and draws the advisor's
/// verdict in a small ImGui window beside the mouse pointer on hover, or beside the
/// selected item when navigating with the keyboard or controller cursor (#16).
/// </summary>
internal sealed class VerdictOverlay
{
    private const float CursorGap = 18f;
    private const float ItemGap = 8f;
    private const float EdgeMargin = 4f;
    private const float MouseHoverMargin = 8f;
    private const float MouseMoveThresholdSquared = 4f;

    private enum FileState
    {
        Unknown,
        Missing,
        Loaded,
        Broken,
    }

    private readonly string verdictsPath;
    private readonly JsonSerializerOptions jsonOptions;
    private readonly IPluginLog log;

    private DateTime lastPollUtc = DateTime.MinValue;
    private readonly VerdictReader reader = new();
    private FileState fileState = FileState.Unknown;

    private Dictionary<string, VerdictEntry> verdicts = new();
    private DateTime? writtenAtUtc;
    private string? characterContentId;
    private string? advisorVersion;

    private ulong lastHoveredItem;
    private Vector2 lastMousePos;
    private bool hasLastMousePos;
    private ScreenRect? lastCursorRect;
    private bool mouseDriven;

    public VerdictOverlay(string verdictsPath, JsonSerializerOptions jsonOptions, IPluginLog log)
    {
        this.verdictsPath = verdictsPath;
        this.jsonOptions = jsonOptions;
        this.log = log;
    }

    public AdviceState State => this.fileState switch
    {
        FileState.Loaded => AdviceState.Loaded,
        FileState.Broken => AdviceState.Broken,
        _ => AdviceState.Missing,
    };

    private HashSet<string>? silent;

    public IReadOnlyDictionary<string, VerdictEntry> Entries => this.verdicts;

    public IReadOnlyList<ReadyRecipe> Recipes { get; private set; } = [];

    public int Count => this.verdicts.Count;

    public DateTime? WrittenAtUtc => this.writtenAtUtc;

    public string? AdvisorVersion => this.advisorVersion;

    /// <summary>Item id and HQ alone match another character's gear too, so a named mismatch is never shown.</summary>
    public bool IsForAnotherCharacter(ulong contentId) =>
        contentId != 0 && !string.IsNullOrEmpty(this.characterContentId)
        && this.characterContentId != contentId.ToString(CultureInfo.InvariantCulture);

    /// <summary>Reads verdicts.json when it has changed; checked once a second unless forced.</summary>
    public void Poll(DateTime nowUtc, bool force = false)
    {
        if (!force && (nowUtc - this.lastPollUtc).TotalSeconds < 1)
            return;
        this.lastPollUtc = nowUtc;

        if (!File.Exists(this.verdictsPath))
        {
            this.Recipes = [];
            this.verdicts = new();
            this.silent = null;
            this.writtenAtUtc = null;
            this.advisorVersion = null;
            this.reader.Reset();
            if (this.fileState != FileState.Missing)
            {
                this.fileState = FileState.Missing;
                this.log.Information("verdicts.json not found at {Path}; hover verdicts hidden until written", this.verdictsPath);
            }
            return;
        }

        try
        {
            var json = this.reader.ReadChanged(this.verdictsPath);
            if (json == null)
                return;
            var parsed = JsonSerializer.Deserialize<VerdictsFile>(json, this.jsonOptions);
            if (parsed?.Verdicts == null || parsed.Verdicts.Values.Any(v =>
                    v == null || v.Name == null || v.Action == null || v.Summary == null))
                throw new InvalidDataException("verdicts object missing or holding a null field");

            this.verdicts = parsed.Verdicts;
            this.silent = parsed.Silent;
            this.Recipes = parsed.Recipes ?? [];
            this.characterContentId = parsed.CharacterContentId;
            this.advisorVersion = parsed.AdvisorVersion;
            this.writtenAtUtc = DateTimeOffset.TryParse(
                parsed.WrittenAt,
                CultureInfo.InvariantCulture,
                DateTimeStyles.AssumeUniversal | DateTimeStyles.AdjustToUniversal,
                out var dto)
                ? dto.UtcDateTime
                : null;
            this.fileState = FileState.Loaded;
            this.log.Information("Loaded {Count} item verdicts from {Path}", this.verdicts.Count, this.verdictsPath);
        }
        catch (Exception ex)
        {
            this.Recipes = [];
            this.verdicts = new();
            this.silent = null;
            this.writtenAtUtc = null;
            this.advisorVersion = null;
            if (ex is IOException or UnauthorizedAccessException)
                this.reader.Reset();
            if (this.fileState != FileState.Broken)
                this.log.Warning(ex, "Could not load {Path}; advice hidden until readable", this.verdictsPath);
            this.fileState = FileState.Broken;
        }
    }

    /// <summary>holds says whether the player carries the item now, by id and HQ.</summary>
    public void Draw(ulong hoveredItem, HoverAnchorInput? anchor = null, Func<uint, bool, bool>? holds = null)
    {
        if (hoveredItem == 0 || this.verdicts.Count == 0)
        {
            this.ResetHoverTracking();
            return;
        }

        var isHq = hoveredItem > 1_000_000;
        var itemId = (uint)(isHq ? hoveredItem - 1_000_000 : hoveredItem);
        var key = $"{itemId}:{(isHq ? "hq" : "nq")}";
        this.verdicts.TryGetValue(key, out var entry);
        var line = entry is not null ? HoverLine.Text(entry, this.writtenAtUtc, DateTime.UtcNow)
            : HoverLine.IsNew(itemId, key, this.silent) && holds?.Invoke(itemId, isHq) == true ? HoverLine.New
            : null;
        if (line is null)
        {
            this.UpdateHoverTracking(hoveredItem, anchor);
            return;
        }

        var mouse = anchor?.MousePos ?? ImGui.GetMousePos();
        var vp = ImGui.GetMainViewport();
        var topLeft = vp.WorkPos + new Vector2(EdgeMargin);
        var bottomRight = vp.WorkPos + vp.WorkSize - new Vector2(EdgeMargin);
        var padding = ImGui.GetStyle().WindowPadding;
        var wrapWidth = Math.Max(1f, bottomRight.X - topLeft.X - (2f * padding.X));
        var size = ImGui.CalcTextSize(line, false, wrapWidth) + (2f * padding);

        var (itemAnchor, anchorIsCursorAddon) = this.ResolveAnchor(hoveredItem, anchor, vp.WorkPos, vp.WorkSize);
        var pos = PlaceBox(mouse, itemAnchor, anchorIsCursorAddon, size, topLeft, bottomRight);

        ImGui.SetNextWindowPos(pos, ImGuiCond.Always);
        // AlwaysAutoResize alone applies the previous frame's size, so moving from a short verdict to a
        // long one would draw one frame at the wrong size.
        ImGui.SetNextWindowSize(size, ImGuiCond.Always);
        ImGui.SetNextWindowBgAlpha(0.88f);
        const ImGuiWindowFlags flags = ImGuiWindowFlags.NoDecoration
                                     | ImGuiWindowFlags.AlwaysAutoResize
                                     | ImGuiWindowFlags.NoSavedSettings
                                     | ImGuiWindowFlags.NoFocusOnAppearing
                                     | ImGuiWindowFlags.NoNav
                                     | ImGuiWindowFlags.NoInputs
                                     | ImGuiWindowFlags.NoMove;
        if (ImGui.Begin("##InventoryAdvisorVerdict", flags))
        {
            ImGui.PushTextWrapPos(padding.X + wrapWidth);
            ImGui.TextUnformatted(line);
            ImGui.PopTextWrapPos();
        }
        ImGui.End();
    }

    internal static Vector2 PlaceBox(
        Vector2 mouse,
        ScreenRect? itemAnchor,
        bool anchorIsCursorAddon,
        Vector2 boxSize,
        Vector2 topLeft,
        Vector2 bottomRight)
    {
        Vector2 pos;
        if (itemAnchor is { IsValid: true } rect)
        {
            // CursorAddon is the pointing hand on the left of the selected item, so its right edge
            // aligns with the item's left edge; an item node uses its own left edge directly.
            var anchorX = anchorIsCursorAddon ? rect.Right : rect.Left;
            pos = new Vector2(anchorX, rect.Bottom + ItemGap);
            // Flip above the item near the bottom edge so horizontal clamping never slides the box over it.
            if (pos.Y + boxSize.Y > bottomRight.Y)
                pos.Y = rect.Top - ItemGap - boxSize.Y;
        }
        else
        {
            pos = mouse + new Vector2(CursorGap);
            // A box pushed left from the right edge would sit on the hovered item if it were also pushed up.
            if (pos.Y + boxSize.Y > bottomRight.Y)
                pos.Y = mouse.Y - CursorGap - boxSize.Y;
        }

        // Max comes last so a window too small for the box keeps the start of the line visible.
        return Vector2.Max(topLeft, Vector2.Min(pos, bottomRight - boxSize));
    }

    internal (ScreenRect? ItemAnchor, bool AnchorIsCursorAddon) ResolveAnchor(
        ulong hoveredItem,
        HoverAnchorInput? input,
        Vector2 viewportPos,
        Vector2 viewportSize)
    {
        if (input is not { } anchor)
        {
            this.ResetHoverTracking();
            return (null, false);
        }

        this.UpdateHoverTracking(hoveredItem, anchor);

        // Pure mouse hover: keep the exact mouse-pointer behavior when the UI cursor is hidden.
        if (!anchor.CursorVisible)
            return (null, false);

        var tooltipRect = UsableItemRect(anchor.TooltipTargetRect, viewportPos, viewportSize);
        if (tooltipRect is { } tr)
        {
            // Even while CursorAddon stays visible from earlier navigation, a mouse hovering a
            // different item sits inside that item's tooltip target node.
            return tr.Contains(anchor.MousePos, MouseHoverMargin)
                ? (null, false)
                : (tr, false);
        }

        var focusRect = UsableItemRect(anchor.FocusNodeRect, viewportPos, viewportSize);
        if (focusRect is { } fr)
        {
            if (fr.Contains(anchor.MousePos, MouseHoverMargin) || this.mouseDriven)
                return (null, false);
            return (fr, false);
        }

        var cursorRect = UsableItemRect(anchor.CursorAddonRect, viewportPos, viewportSize);
        if (cursorRect is { } cr && !this.mouseDriven)
            return (cr, true);

        return (null, false);
    }

    private void ResetHoverTracking()
    {
        this.lastHoveredItem = 0;
        this.hasLastMousePos = false;
        this.lastCursorRect = null;
        this.mouseDriven = false;
    }

    private void UpdateHoverTracking(ulong hoveredItem, HoverAnchorInput? input)
    {
        if (input is not { } anchor)
            return;

        var currentCursorRect = anchor.FocusNodeRect ?? anchor.CursorAddonRect;
        var mouseMoved = this.hasLastMousePos
            && Vector2.DistanceSquared(anchor.MousePos, this.lastMousePos) > MouseMoveThresholdSquared;
        var cursorMoved = currentCursorRect != this.lastCursorRect;

        if (!anchor.CursorVisible)
        {
            this.mouseDriven = true;
        }
        else if (cursorMoved)
        {
            this.mouseDriven = false;
        }
        else if (hoveredItem != this.lastHoveredItem)
        {
            this.mouseDriven = mouseMoved;
        }

        this.lastHoveredItem = hoveredItem;
        this.lastMousePos = anchor.MousePos;
        this.hasLastMousePos = true;
        this.lastCursorRect = currentCursorRect;
    }

    private static ScreenRect? UsableItemRect(ScreenRect? candidate, Vector2 viewportPos, Vector2 viewportSize)
    {
        if (candidate is not { IsValid: true } rect)
            return null;

        // Ignore whole-window or off-screen nodes so an unexpected container node cannot pull the box away.
        if (viewportSize.X > 0f && rect.Width > viewportSize.X * 0.75f)
            return null;
        if (viewportSize.Y > 0f && rect.Height > viewportSize.Y * 0.5f)
            return null;
        if (rect.Right < viewportPos.X || rect.Left > viewportPos.X + viewportSize.X ||
            rect.Bottom < viewportPos.Y || rect.Top > viewportPos.Y + viewportSize.Y)
            return null;

        return rect;
    }

    internal static string? FormatAge(DateTime? writtenAtUtc, DateTime nowUtc) =>
        RetainerStatusText.FormatAge(writtenAtUtc, nowUtc);
}
