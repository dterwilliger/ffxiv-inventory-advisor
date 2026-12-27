namespace InventoryAdvisor;

/// <summary>Pure formatting for ages, so it can be unit-tested offline.</summary>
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
}
