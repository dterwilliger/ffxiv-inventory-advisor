using System.Globalization;
using System.Numerics;
using System.Text.Json;
using Dalamud.Bindings.ImGui;
using Dalamud.Plugin.Services;

namespace InventoryAdvisor;

/// <summary>
/// Watches verdicts.json (parsing only when the file changes) and draws the advisor's
/// verdict in a small ImGui window beside the cursor when hovering a rated item (#16).
/// </summary>
internal sealed class VerdictOverlay
{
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
    private DateTime lastWriteUtc = DateTime.MinValue;
    private long lastLength = -1;
    private FileState fileState = FileState.Unknown;

    private Dictionary<string, VerdictEntry> verdicts = new();
    private DateTime? writtenAtUtc;

    public VerdictOverlay(string verdictsPath, JsonSerializerOptions jsonOptions, IPluginLog log)
    {
        this.verdictsPath = verdictsPath;
        this.jsonOptions = jsonOptions;
        this.log = log;
    }

    public void Poll(DateTime nowUtc)
    {
        if ((nowUtc - this.lastPollUtc).TotalSeconds < 1)
            return;
        this.lastPollUtc = nowUtc;

        if (!File.Exists(this.verdictsPath))
        {
            this.verdicts = new();
            this.writtenAtUtc = null;
            this.lastWriteUtc = DateTime.MinValue;
            this.lastLength = -1;
            if (this.fileState != FileState.Missing)
            {
                this.fileState = FileState.Missing;
                this.log.Information("verdicts.json not found at {Path}; hover verdicts hidden until written", this.verdictsPath);
            }
            return;
        }

        FileInfo info;
        try
        {
            info = new FileInfo(this.verdictsPath);
        }
        catch (Exception ex)
        {
            if (this.fileState != FileState.Broken)
            {
                this.fileState = FileState.Broken;
                this.log.Warning(ex, "Could not stat {Path}; hover verdicts hidden until file changes", this.verdictsPath);
            }
            return;
        }

        if (info.LastWriteTimeUtc == this.lastWriteUtc && info.Length == this.lastLength)
            return;

        this.lastWriteUtc = info.LastWriteTimeUtc;
        this.lastLength = info.Length;

        try
        {
            var json = File.ReadAllText(this.verdictsPath);
            var parsed = JsonSerializer.Deserialize<VerdictsFile>(json, this.jsonOptions);
            if (parsed?.Verdicts == null)
                throw new InvalidDataException("verdicts object missing");

            this.verdicts = parsed.Verdicts;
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
            this.verdicts = new();
            this.writtenAtUtc = null;
            this.fileState = FileState.Broken;
            this.log.Warning(ex, "Could not parse {Path}; hover verdicts hidden until file changes", this.verdictsPath);
        }
    }

    public void Draw(ulong hoveredItem)
    {
        if (hoveredItem == 0 || this.verdicts.Count == 0)
            return;

        var isHq = hoveredItem > 1_000_000;
        var itemId = (uint)(isHq ? hoveredItem - 1_000_000 : hoveredItem);
        var key = $"{itemId}:{(isHq ? "hq" : "nq")}";
        if (!this.verdicts.TryGetValue(key, out var entry))
            return;

        var baseText = string.IsNullOrWhiteSpace(entry.Summary) ? entry.Action : entry.Summary;
        if (string.IsNullOrWhiteSpace(baseText))
            return;

        var age = FormatAge(this.writtenAtUtc, DateTime.UtcNow);
        var line = age is not null ? $"{baseText} ({age})" : baseText;

        const float cursorGap = 18f;
        const float edgeMargin = 4f;
        var mouse = ImGui.GetMousePos();
        var vp = ImGui.GetMainViewport();
        var topLeft = vp.WorkPos + new Vector2(edgeMargin);
        var bottomRight = vp.WorkPos + vp.WorkSize - new Vector2(edgeMargin);
        var padding = ImGui.GetStyle().WindowPadding;
        var wrapWidth = Math.Max(1f, bottomRight.X - topLeft.X - (2f * padding.X));
        var size = ImGui.CalcTextSize(line, false, wrapWidth) + (2f * padding);

        var pos = mouse + new Vector2(cursorGap);
        // A box pushed left from the right edge would sit on the hovered item if it were also pushed up.
        if (pos.Y + size.Y > bottomRight.Y)
            pos.Y = mouse.Y - cursorGap - size.Y;
        // Max comes last so a window too small for the box keeps the start of the line visible.
        pos = Vector2.Max(topLeft, Vector2.Min(pos, bottomRight - size));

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

    private static string? FormatAge(DateTime? writtenAtUtc, DateTime nowUtc)
    {
        if (writtenAtUtc is null)
            return null;
        var elapsed = nowUtc - writtenAtUtc.Value;
        if (elapsed.TotalMinutes < 1)
            return "just now";
        var minutes = (int)elapsed.TotalMinutes;
        if (minutes < 60)
            return $"{minutes}m ago";
        var hours = minutes / 60;
        if (hours < 24)
            return $"{hours}h ago";
        var days = hours / 24;
        return $"{days}d ago";
    }
}
