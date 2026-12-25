namespace InventoryAdvisor;

/// <summary>
/// Tells items moved between the player and an open retainer apart from a retainer that is still loading.
/// The game's own retainer item count (RetainerManager.Retainer.ItemCount) is the value from when her window opened and
/// does not follow entrusts or withdrawals. So once a retainer has been saved with her window open, a later read is
/// trusted when every item that changed on her changed the opposite way on the player.
/// No game calls here, so it can be checked without the game.
/// </summary>
public static class RetainerMoves
{
    /// <summary>Gil comes and goes with market sales and purchases, so neither side counts it.</summary>
    private static readonly HashSet<string> IgnoredContainers = new(StringComparer.Ordinal)
    {
        "RetainerGil", "Currency",
    };

    /// <summary>Total quantity per item (id and quality) across the given items, gil left out.</summary>
    public static Dictionary<string, long> Totals(IEnumerable<ItemEntry> items)
    {
        var totals = new Dictionary<string, long>(StringComparer.Ordinal);
        foreach (var item in items)
        {
            if (IgnoredContainers.Contains(item.Container))
                continue;

            var key = $"{item.ItemId}/{(item.Hq ? "hq" : "nq")}/{(item.Collectable ? "c" : "-")}";
            totals[key] = totals.GetValueOrDefault(key) + item.Quantity;
        }

        return totals;
    }

    /// <summary>Fewer entries than this in a container can match another retainer's by chance.</summary>
    private const int MinSharedEntries = 3;

    /// <summary>
    /// The containers in <paramref name="mine"/> that hold exactly what the same container holds in
    /// <paramref name="other"/> (same slots, items and quantities): a retainer the game has only half loaded still
    /// shows the last retainer's there. On 2026-11-24 Quill'keeper's pages 1-6 were hers but her page 7, market
    /// listings, gear and gil were still Ironkeeper's. A container counts when it holds at least 3 entries, or when it
    /// is gil and not 0, so two retainers that happen to hold the same one or two items still save.
    /// </summary>
    public static List<string> SharedContainers(List<ItemEntry> mine, List<ItemEntry> other)
    {
        static string Key(ItemEntry i) => $"{i.Slot}/{i.ItemId}/{i.Quantity}/{i.Hq}";
        var theirs = other.GroupBy(i => i.Container, StringComparer.Ordinal)
            .ToDictionary(g => g.Key, g => g.Select(Key).OrderBy(k => k, StringComparer.Ordinal).ToList(), StringComparer.Ordinal);
        var shared = new List<string>();
        foreach (var group in mine.GroupBy(i => i.Container, StringComparer.Ordinal))
        {
            var entries = group.ToList();
            var counts = group.Key == "RetainerGil" ? entries.Sum(i => (long)i.Quantity) > 0 : entries.Count >= MinSharedEntries;
            if (!counts || !theirs.TryGetValue(group.Key, out var them))
                continue;

            if (entries.Select(Key).OrderBy(k => k, StringComparer.Ordinal).SequenceEqual(them))
                shared.Add(group.Key);
        }

        shared.Sort(StringComparer.Ordinal);
        return shared;
    }

    /// <summary>
    /// True when every item whose total changed on the retainer since her last save changed by the opposite amount on
    /// the player: an entrust or a withdrawal, not another retainer's items or a half-loaded read.
    /// <paramref name="changed"/> is how many items changed on her (0 when she holds the same items, e.g. after a sort).
    /// </summary>
    public static bool Mirrored(
        Dictionary<string, long> retainerBefore, Dictionary<string, long> retainerNow,
        Dictionary<string, long> playerBefore, Dictionary<string, long> playerNow,
        out int changed)
    {
        changed = 0;
        var mirrored = true;
        foreach (var key in retainerBefore.Keys.Union(retainerNow.Keys))
        {
            var onRetainer = retainerNow.GetValueOrDefault(key) - retainerBefore.GetValueOrDefault(key);
            if (onRetainer == 0)
                continue;

            changed++;
            var onPlayer = playerNow.GetValueOrDefault(key) - playerBefore.GetValueOrDefault(key);
            if (onPlayer != -onRetainer)
                mirrored = false;
        }

        return mirrored;
    }
}
