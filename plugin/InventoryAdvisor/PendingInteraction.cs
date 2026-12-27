namespace InventoryAdvisor;

/// <summary>What became of an interaction: whether the game showed it open before the wait ran out.</summary>
public sealed record InteractionOutcome(bool Opened, string Name, float Distance, ulong Result);

/// <summary>
/// The one interaction an interact.txt asks for, and the wait for the game to show it open. It is tried once:
/// whoever wrote the file cannot take a later try back, and may no longer be alone at the PC by then.
/// No game calls here, so it can be checked without the game.
/// </summary>
public sealed class PendingInteraction
{
    private (string Name, float Distance, ulong Result, DateTime DeadlineUtc)? pending;

    /// <param name="interact">Makes the game call and returns what it returned.</param>
    public void Begin(string name, float distance, Func<ulong> interact, DateTime now) =>
        this.pending = (name, distance, interact(), now.AddSeconds(3));

    public void Drop() => this.pending = null;

    /// <summary>The outcome, once: null while there is nothing to report.</summary>
    public InteractionOutcome? Check(DateTime now, bool occupied)
    {
        if (this.pending is not { } p || (!occupied && now < p.DeadlineUtc))
            return null;

        this.pending = null;
        return new InteractionOutcome(occupied, p.Name, p.Distance, p.Result);
    }
}
