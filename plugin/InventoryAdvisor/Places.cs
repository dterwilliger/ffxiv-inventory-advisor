using System.Globalization;
using System.Text.RegularExpressions;

namespace InventoryAdvisor;

/// <summary>One stack the game holds now. Container is the GameInventoryType name, as in state.json.</summary>
internal readonly record struct HeldStack(string Container, int Slot, uint ItemId, bool Hq, int Quantity);

/// <summary>
/// One row of the window. Free is null when the place has not been read, and Hint then says how to
/// read it. Retainer is the retainer's name, which the advice uses to tell retainers' slots apart.
/// </summary>
internal sealed record Place(
    string Name,
    int? Free,
    IReadOnlyList<HeldStack> Stacks,
    string? Retainer = null,
    string? Hint = null,
    DateTime? ReadAtUtc = null);

/// <summary>A held stack the window lists. To is where a move takes it; Reason is what pointing at it shows.</summary>
internal sealed record PlacedItem(VerdictEntry Entry, HeldStack Held, string At, string? To, string Reason)
{
    /// <summary>Where it is, and for a move where it goes; the armoury has no saved positions.</summary>
    public string Position => this.To is null ? this.At : $"{this.At} to {this.To}".TrimStart();
}

internal sealed record PlaceRow(Place Place, IReadOnlyList<PlacedItem> Safe, IReadOnlyList<PlacedItem> Move);

/// <summary>A retainer the game lists, or one saved earlier. Items is null until it has been opened.</summary>
internal sealed record KnownRetainer(string Name, IReadOnlyList<HeldStack>? Items, DateTime? SeenAtUtc);

/// <summary>Matches what is held now against the last advice, so counts follow items as they leave.</summary>
internal static class Places
{
    /// <summary>An armoury kind has a row only when this few of its slots are free.</summary>
    public const int ArmouryNearlyFull = 3;

    public const int BagSlots = 140;
    public const int SaddlebagSlots = 70;
    public const int RetainerSlots = 175;

    /// <summary>The armoire and dresser have a row only when never opened, or not for this long.</summary>
    public static readonly TimeSpan StorageStale = TimeSpan.FromDays(7);

    public static string Key(uint itemId, bool hq) => $"{itemId}:{(hq ? "hq" : "nq")}";

    public static Place Saddlebag(bool read, IReadOnlyList<HeldStack> stacks)
    {
        if (!read)
            return new Place("Saddlebag", null, [], Hint: "open it once: /saddlebag");
        // The second saddlebag is bought, so it counts only once something is in it.
        var premium = stacks.Any(s => s.Container.StartsWith("Premium", StringComparison.Ordinal));
        return new Place("Saddlebag", SaddlebagSlots * (premium ? 2 : 1) - stacks.Count, stacks);
    }

    /// <summary>One row each; with none known, one row saying how to get them.</summary>
    public static IEnumerable<Place> Retainers(int? listed, IReadOnlyList<KnownRetainer> known)
    {
        foreach (var retainer in known)
        {
            // Market listings and what the retainer wears take none of the 175 slots.
            var stacks = retainer.Items?.Where(s => s.Container.StartsWith("RetainerPage", StringComparison.Ordinal)).ToList();
            yield return stacks is not null
                ? new Place(retainer.Name, RetainerSlots - stacks.Count, stacks, retainer.Name, ReadAtUtc: retainer.SeenAtUtc)
                : new Place(retainer.Name, null, [], retainer.Name, "open at a bell");
        }

        if (listed is null && known.Count == 0 || listed > known.Count)
            yield return new Place("Retainers", null, [], Hint: "open each at a bell");
    }

    public static Place? Storage(string name, string hint, DateTime? seenAtUtc, DateTime nowUtc)
    {
        if (seenAtUtc is not { } seen)
            return new Place(name, null, [], Hint: hint);
        return nowUtc - seen > StorageStale
            ? new Place(name, null, [], Hint: $"opened {RetainerStatusText.FormatAge(seen, nowUtc)}")
            : null;
    }

    public static PlaceRow Row(
        Place place,
        IReadOnlyDictionary<string, VerdictEntry>? verdicts,
        IReadOnlySet<uint>? kept)
    {
        var safe = new List<PlacedItem>();
        var move = new List<PlacedItem>();
        foreach (var held in verdicts is null ? [] : place.Stacks)
        {
            if (!verdicts!.TryGetValue(Key(held.ItemId, held.Hq), out var entry))
                continue;
            var advice = entry.Stacks?.FirstOrDefault(s =>
                s.Container == held.Container && s.Slot == held.Slot && s.Retainer == place.Retainer
                && s.Amount == held.Quantity);
            var decision = advice?.Decision ?? (entry.AnyCopy ? "safe" : null);
            var reason = advice?.Line ?? entry.Line ?? entry.Summary;
            var item = new PlacedItem(entry, held, advice?.At ?? string.Empty, advice?.To, reason);
            if (decision == "safe" && kept?.Contains(held.ItemId) != true)
                safe.Add(item);
            else if (decision == "move")
                move.Add(item);
        }

        return new PlaceRow(place, InScreenOrder(safe), InScreenOrder(move));
    }

    /// <summary>Tab by tab and slot by slot, so the list can be walked once; unknown positions last.</summary>
    private static List<PlacedItem> InScreenOrder(List<PlacedItem> items) => items
        .OrderBy(i => i.At.Length == 0)
        .ThenBy(i => i.At.StartsWith("premium", StringComparison.Ordinal))
        .ThenBy(i => Regex.Replace(i.At, "[0-9]+", n => n.Value.PadLeft(3, '0')), StringComparer.Ordinal)
        .ToList();

    /// <summary>Everything that waits on the player: a stack with no proof either way, or a look to answer.</summary>
    public static IEnumerable<VerdictEntry> YourCall(IEnumerable<VerdictEntry> verdicts) => verdicts
        .Where(e => e.Remove == "ask" || e.AskLook == true || e.Stacks?.Any(s => s.Decision == "ask") == true)
        .OrderBy(e => e.Name, StringComparer.OrdinalIgnoreCase);

    /// <summary>Every item with a matching name, whatever its advice.</summary>
    public static IEnumerable<VerdictEntry> Find(IEnumerable<VerdictEntry> verdicts, string search) => verdicts
        .Where(e => e.Name.Contains(search, StringComparison.OrdinalIgnoreCase))
        .OrderBy(e => e.Name, StringComparer.OrdinalIgnoreCase);

    /// <summary>The reason that makes the item the player's call, else its line.</summary>
    public static string Reason(VerdictEntry entry) =>
        entry.Stacks?.FirstOrDefault(s => s.Decision == "ask" && s.Line != null)?.Line ?? entry.Line ?? entry.Summary;

    /// <summary>Where the advice saw the item: one stack's position, the places of several, or where it is stored.</summary>
    public static string Where(VerdictEntry entry)
    {
        var stacks = entry.Stacks ?? [];
        if (stacks.Count == 0)
            return string.Join("; ", entry.Where);
        var places = string.Join(", ", stacks.Select(s => s.Retainer ?? ContainerName(s.Container)).Distinct());
        if (stacks.Count > 1)
            return $"{stacks.Count} stacks: {places}";
        return string.IsNullOrEmpty(stacks[0].At) ? places : $"{places}, {stacks[0].At}";
    }

    private static string ContainerName(string container) => container switch
    {
        _ when container.StartsWith("Inventory", StringComparison.Ordinal) => "Bags",
        _ when container.Contains("SaddleBag", StringComparison.Ordinal) => "Saddlebag",
        _ when container.StartsWith("Armory", StringComparison.Ordinal) => "Armoury",
        "EquippedItems" => "Worn",
        _ => container,
    };
}

/// <summary>
/// The one chat line before the bags fill. It speaks when free slots fall to the line, then not again
/// until they have been above it.
/// </summary>
internal sealed class LowBagWarning
{
    private bool said;

    /// <summary>Room for what each retainer's venture brings back, as the plan command reserves it.</summary>
    public static int Threshold(int retainers) => Math.Max(4, 2 * retainers);

    public void Reset() => this.said = false;

    public string? Observe(int free, int retainers, int safe, int move)
    {
        if (free > Threshold(retainers))
        {
            this.said = false;
            return null;
        }

        if (this.said)
            return null;
        this.said = true;
        var more = safe > 0 ? $", {safe} safe to remove" : move > 0 ? $", {move} can move" : string.Empty;
        return $"{Slots(free)} left{more}.";
    }

    /// <summary>The refresh result: what is free in the bags and how much of the rest can go.</summary>
    public static string Refreshed(string? warning, int free, int safe) =>
        (warning is null ? string.Empty : warning + " ")
        + string.Create(CultureInfo.InvariantCulture, $"{Slots(free)} free, {safe} safe to remove.");

    private static string Slots(int count) => count == 1 ? "1 bag slot" : $"{count} bag slots";
}
