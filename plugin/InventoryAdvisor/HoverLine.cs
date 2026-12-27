namespace InventoryAdvisor;

/// <summary>The words drawn beside a hovered item.</summary>
internal static class HoverLine
{
    internal const string New = "New: press Refresh";

    /// <summary>The advice's age shows only once it is over a day old: a younger one changes nothing.</summary>
    internal static string? Text(VerdictEntry entry, DateTime? writtenAtUtc, DateTime nowUtc)
    {
        var text = new[] { entry.Line, entry.Summary, entry.Action }.FirstOrDefault(t => !string.IsNullOrWhiteSpace(t));
        if (text is null || writtenAtUtc is not { } written || nowUtc - written <= TimeSpan.FromDays(1))
            return text;
        return $"{text} ({RetainerStatusText.FormatAge(written, nowUtc)})";
    }

    /// <summary>
    /// An item without advice is new unless the advisor listed it as silent. Crystals and currency (ids below
    /// 20) are never read, and a file from an older advisor cannot tell the two apart.
    /// </summary>
    internal static bool IsNew(uint itemId, string key, IReadOnlySet<string>? silent) =>
        itemId >= 20 && silent is not null && !silent.Contains(key);
}
