namespace InventoryAdvisor;

/// <summary>Name and last-seen UTC time of a saved retainer, for the status window.</summary>
internal sealed record SavedRetainerInfo(string Name, DateTime? SeenAtUtc);

/// <summary>The game's retainer list. Unlisted: an entry it has not filled in, so "all read" cannot be said.</summary>
internal sealed record RetainerRoster(
    int Count,
    IReadOnlyList<SavedRetainerInfo> Read,
    IReadOnlyList<string> ToOpen,
    bool Unlisted);

/// <summary>Pure formatting for ages and the Retainers line in the status window so it can be unit-tested offline.</summary>
internal static class RetainerStatusText
{
    public static string? FormatAge(DateTime? atUtc, DateTime nowUtc)
    {
        if (atUtc is null)
            return null;
        var elapsed = nowUtc - atUtc.Value;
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

    public static (bool Done, string Detail) FormatLine(
        RetainerRoster? roster,
        IReadOnlyList<SavedRetainerInfo> savedRetainers,
        DateTime nowUtc)
    {
        if (roster is { } r)
        {
            var readAges = FormatAges(r.Read, nowUtc);
            if (r.ToOpen.Count > 0)
            {
                var detail = $"open {string.Join(", ", r.ToOpen)} at a summoning bell";
                return (false, readAges != null ? $"{detail}; read: {readAges}" : detail);
            }

            if (r.Unlisted)
            {
                var detail = "use a summoning bell so the game lists them all";
                return (false, readAges != null ? $"{detail}; read: {readAges}" : detail);
            }

            if (r.Count == 0)
                return (true, "you have none");

            return (true, readAges != null ? $"all {r.Count} read: {readAges}" : $"all {r.Count} read");
        }

        if (savedRetainers.Count == 0)
            return (false, "use a summoning bell and open each one");

        return (false, $"saved earlier, not checked for this character: {FormatAges(savedRetainers, nowUtc)}. Use a summoning bell");
    }

    public static string? FormatAges(IReadOnlyList<SavedRetainerInfo> retainers, DateTime nowUtc)
    {
        if (retainers.Count == 0)
            return null;

        var parts = new string[retainers.Count];
        for (var i = 0; i < retainers.Count; i++)
        {
            var age = FormatAge(retainers[i].SeenAtUtc, nowUtc) ?? "date unknown";
            parts[i] = $"{retainers[i].Name} ({age})";
        }

        return string.Join(", ", parts);
    }
}
