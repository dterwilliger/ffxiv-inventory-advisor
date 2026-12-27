namespace InventoryAdvisor;

internal enum RetainerMergeLogLevel
{
    Debug,
    Information,
    Warning,
}

internal readonly record struct RetainerMergeResult(
    bool Changed,
    bool Stale,
    RetainerMergeLogLevel? LogLevel,
    string? LogMessage);

internal sealed record RetainerReadCandidate(
    string Id,
    string Name,
    int GameItemCount,
    List<ItemEntry> Items);

/// <summary>
/// Validates and merges a retainer read into the saved retainer map without game calls,
/// preserving cross-retainer load safeguards while keeping seenAt at the last genuine read.
/// </summary>
internal sealed class RetainerSnapshotMerger
{
    private string? confirmedRetainerId;
    private Dictionary<string, long>? confirmedRetainerTotals;
    private Dictionary<string, long>? confirmedPlayerTotals;
    private int confirmedPageItems;

    public string? ConfirmedRetainerId => this.confirmedRetainerId;

    public void ForgetConfirmed()
    {
        this.confirmedRetainerId = null;
        this.confirmedRetainerTotals = null;
        this.confirmedPlayerTotals = null;
        this.confirmedPageItems = 0;
    }

    public RetainerMergeResult Merge(
        Dictionary<string, RetainerRecord> retainers,
        RetainerReadCandidate candidate,
        IReadOnlyList<ItemEntry> playerInventory,
        DateTime nowUtc,
        bool closingFlush = false)
    {
        var id = candidate.Id;
        if (closingFlush)
        {
            if (this.confirmedRetainerId != id)
            {
                this.ForgetConfirmed();
                return new RetainerMergeResult(Changed: false, Stale: false, LogLevel: null, LogMessage: null);
            }
        }
        else if (this.confirmedRetainerId != id)
        {
            this.ForgetConfirmed();
        }

        // Switching retainers quickly can leave the previous retainer's items in the containers
        // for a moment. On 2026-09-29 that saved Kitaret's 198 items, slot for slot, as Ironkeeper's.
        // An exact match with a different retainer means the game has not loaded this one yet.
        var pageItems = candidate.Items.Count(i => i.Container.StartsWith("RetainerPage", StringComparison.Ordinal));
        var copyOf = retainers.FirstOrDefault(r => r.Key != id && r.Value.Items.Count > 0 && SameItems(r.Value.Items, candidate.Items));

        // A retainer whose pages are far off the game's own item count is still loading: on 2026-10-15
        // Ironkeeper was saved with 0 of its 173 stacks, and Quill'keeper with 173 for its 162. Small
        // differences (1-3) are normal while items move, so once she is saved with her window open only a
        // larger gap waits.
        var loading = candidate.GameItemCount > 0 && Math.Abs(pageItems - candidate.GameItemCount) > 3;

        // Her first save after her window opens, or after a switch, needs her pages to match
        // the game's count exactly and none of her containers to hold exactly what another retainer's does.
        // On 2026-11-24 Quill'keeper was saved with 170 for her 169 under the gap of 3, while her page 7,
        // market listings, gear and gil were still Ironkeeper's.
        var firstRead = this.confirmedRetainerId == null;
        var countOff = candidate.GameItemCount > 0 && pageItems != candidate.GameItemCount;
        var shared = firstRead && copyOf.Value == null
            ? retainers.Where(r => r.Key != id)
                  .Select(r => (r.Value.Name, Containers: RetainerMoves.SharedContainers(candidate.Items, r.Value.Items)))
                  .FirstOrDefault(s => s.Containers.Count > 0)
            : default;

        var hasSaved = retainers.TryGetValue(id, out var saved);
        var unchanged = hasSaved && saved != null
            && string.Equals(saved.Name, candidate.Name, StringComparison.Ordinal)
            && SameSnapshot(saved.Items, candidate.Items);

        // The game's item count is the one from when her window opened, so after an entrust or
        // a withdrawal it no longer fits her pages (on 2026-11-24 it stayed at 159 while her pages went to
        // 165). Once she has been saved with her window open, a read is saved when every item that changed
        // on her changed the opposite way on the player since that save.
        var retainerTotals = RetainerMoves.Totals(candidate.Items);
        var playerTotals = RetainerMoves.Totals(playerInventory);
        var moved = 0;
        var mirrored = this.confirmedRetainerTotals != null && this.confirmedPlayerTotals != null
            && RetainerMoves.Mirrored(this.confirmedRetainerTotals, retainerTotals,
                                      this.confirmedPlayerTotals, playerTotals, out moved);

        var save = false;
        var stale = false;
        RetainerMergeLogLevel? logLevel = null;
        string? logMessage = null;

        if (copyOf.Value != null)
        {
            stale = true;
            logLevel = RetainerMergeLogLevel.Warning;
            logMessage = $"Retainer {candidate.Name} still shows {copyOf.Value.Name}'s items; waiting for the game to load it";
        }
        else if (shared.Containers != null)
        {
            stale = true;
            logLevel = RetainerMergeLogLevel.Warning;
            logMessage = $"Retainer {candidate.Name} still shows {shared.Name}'s items in {string.Join(", ", shared.Containers)}; waiting for the game to load it";
        }
        else if (firstRead && countOff)
        {
            stale = true;
            logLevel = RetainerMergeLogLevel.Warning;
            logMessage = $"Retainer {candidate.Name}: {pageItems} items in its pages but the game counts {candidate.GameItemCount}; waiting for it to load";
        }
        else if (firstRead)
        {
            logLevel = RetainerMergeLogLevel.Information;
            logMessage = $"Retainer {candidate.Name}: {pageItems} items in its pages, game item count {candidate.GameItemCount}";
            save = true;
        }
        else if (unchanged)
        {
            // Keep the existing SeenAt and avoid rewriting retainers.json when nothing changed
            // since the retainer was confirmed in this open session.
            if (closingFlush)
                this.ForgetConfirmed();
            else
                this.confirmedPlayerTotals = playerTotals;

            return new RetainerMergeResult(
                Changed: false,
                Stale: false,
                LogLevel: RetainerMergeLogLevel.Debug,
                LogMessage: $"Retainer {candidate.Name}: {pageItems} items in its pages, unchanged");
        }
        else if (mirrored)
        {
            if (moved > 0)
            {
                logLevel = RetainerMergeLogLevel.Information;
                logMessage = $"Captured retainer:{id} after items moved: {moved} kinds of item, {this.confirmedPageItems} -> {pageItems} items in its pages "
                           + $"(the game's count {candidate.GameItemCount} is from when her window opened)";
            }
            else if (pageItems == candidate.GameItemCount)
            {
                logLevel = RetainerMergeLogLevel.Information;
                logMessage = $"Retainer {candidate.Name}: {pageItems} items in its pages, game item count {candidate.GameItemCount}";
            }
            else
            {
                logLevel = RetainerMergeLogLevel.Information;
                logMessage = $"Retainer {candidate.Name}: {pageItems} items in its pages, as at her last save "
                           + $"(the game's count {candidate.GameItemCount} is from when her window opened)";
            }

            save = true;
        }
        else if (loading)
        {
            stale = true;
            logLevel = RetainerMergeLogLevel.Warning;
            logMessage = $"Retainer {candidate.Name}: {pageItems} items in its pages but the game counts {candidate.GameItemCount}, and what changed on her "
                       + $"since her last save ({this.confirmedPageItems} items) did not leave or reach the player's inventory; waiting";
        }
        else
        {
            if (pageItems == candidate.GameItemCount)
            {
                logLevel = RetainerMergeLogLevel.Information;
                logMessage = $"Retainer {candidate.Name}: {pageItems} items in its pages, game item count {candidate.GameItemCount}";
            }
            else
            {
                logLevel = RetainerMergeLogLevel.Warning;
                logMessage = $"Retainer {candidate.Name}: {pageItems} items in its pages, game item count {candidate.GameItemCount}; saving her, "
                           + "as a gap of 3 or less is normal while items move";
            }

            save = true;
        }

        if (save)
        {
            var record = new RetainerRecord
            {
                Name = candidate.Name,
                SeenAt = nowUtc.ToString("o"),
                Items = candidate.Items,
            };
            if (saved != null)
            {
                record.ClassJob = saved.ClassJob;
                record.Level = saved.Level;
                record.VentureId = saved.VentureId;
                record.VentureComplete = saved.VentureComplete;
                record.MarketItemCount = saved.MarketItemCount;
                record.Gil = saved.Gil;
            }

            retainers[id] = record;
            if (closingFlush)
            {
                this.ForgetConfirmed();
            }
            else
            {
                this.confirmedRetainerId = id;
                this.confirmedRetainerTotals = retainerTotals;
                this.confirmedPlayerTotals = playerTotals;
                this.confirmedPageItems = pageItems;
            }

            return new RetainerMergeResult(Changed: true, Stale: false, LogLevel: logLevel, LogMessage: logMessage);
        }

        if (closingFlush)
            this.ForgetConfirmed();

        return new RetainerMergeResult(Changed: false, Stale: stale, LogLevel: logLevel, LogMessage: logMessage);
    }

    /// <summary>Matches two retainer item lists for cross-retainer copy detection.</summary>
    internal static bool SameItems(List<ItemEntry> a, List<ItemEntry> b)
    {
        if (a.Count != b.Count)
            return false;

        static string Key(ItemEntry i) => $"{i.Container}/{i.Slot}/{i.ItemId}/{i.Quantity}/{i.Hq}";
        var left = a.Select(Key).OrderBy(k => k, StringComparer.Ordinal);
        var right = b.Select(Key).OrderBy(k => k, StringComparer.Ordinal);
        return left.SequenceEqual(right);
    }

    /// <summary>
    /// Full equality check for a single retainer's saved items, including market asking prices
    /// and item attributes, so price edits or dyes still trigger a save while open.
    /// </summary>
    internal static bool SameSnapshot(List<ItemEntry> a, List<ItemEntry> b)
    {
        if (a.Count != b.Count)
            return false;

        static string Key(ItemEntry i)
        {
            var stains = i.Stains.Count > 0 ? string.Join(",", i.Stains) : string.Empty;
            var materia = i.Materia.Count > 0
                ? string.Join(",", i.Materia.Select(m => $"{m.Id}:{m.Grade}"))
                : string.Empty;
            return $"{i.Container}/{i.Slot}/{i.ItemId}/{i.Quantity}/{i.Hq}/{i.Collectable}/{i.Spiritbond}/{i.Condition}/{i.GlamourId}/{i.Price}/{stains}/{materia}";
        }

        var left = a.Select(Key).OrderBy(k => k, StringComparer.Ordinal);
        var right = b.Select(Key).OrderBy(k => k, StringComparer.Ordinal);
        return left.SequenceEqual(right);
    }
}
