namespace InventoryAdvisor;

internal readonly record struct RetainerBellTransition(
    bool IsRetainerOpen,
    bool ClosedRetainer,
    bool StartingNewSummon);

/// <summary>
/// Tracks whether a retainer is currently summoned at a summoning bell from
/// ConditionFlag.OccupiedSummoningBell and whether RetainerList is visible.
/// The game keeps RetainerManager.GetActiveRetainer() pointing at the last
/// selected retainer and leaves RetainerPage1.IsLoaded true after dismissal,
/// so gating reads on an active bell session prevents post-dismissal writes
/// from re-stamping seenAt.
/// </summary>
public sealed class RetainerBellSession
{
    /// <summary>
    /// Closing RetainerList with Escape clears OccupiedSummoningBell a few
    /// frames later. Waiting briefly before treating the closed list as a
    /// summoned retainer prevents that exit gap from reading a stale retainer.
    /// </summary>
    public static readonly TimeSpan SummonSettleDelay = TimeSpan.FromSeconds(1);

    private enum BellState
    {
        Initial,
        Away,
        OpeningBell,
        AtBellList,
        LeavingBellList,
        RetainerOpen,
    }

    private BellState state = BellState.Initial;
    private DateTime leftListAtUtc;

    public bool IsRetainerOpen => this.state == BellState.RetainerOpen;

    public void Reset()
    {
        this.state = BellState.Away;
        this.leftListAtUtc = DateTime.MinValue;
    }

    internal RetainerBellTransition Observe(bool occupiedSummoningBell, bool retainerListVisible, DateTime nowUtc)
    {
        var previous = this.state;
        switch (this.state)
        {
            case BellState.Initial:
                if (!occupiedSummoningBell)
                    this.state = BellState.Away;
                else if (retainerListVisible)
                    this.state = BellState.AtBellList;
                else
                    this.state = BellState.RetainerOpen;
                break;

            case BellState.Away:
                if (occupiedSummoningBell)
                    this.state = retainerListVisible ? BellState.AtBellList : BellState.OpeningBell;
                break;

            case BellState.OpeningBell:
                if (!occupiedSummoningBell)
                    this.state = BellState.Away;
                else if (retainerListVisible)
                    this.state = BellState.AtBellList;
                break;

            case BellState.AtBellList:
                if (!occupiedSummoningBell)
                {
                    this.state = BellState.Away;
                }
                else if (!retainerListVisible)
                {
                    this.state = BellState.LeavingBellList;
                    this.leftListAtUtc = nowUtc;
                }
                break;

            case BellState.LeavingBellList:
                if (!occupiedSummoningBell)
                {
                    this.state = BellState.Away;
                }
                else if (retainerListVisible)
                {
                    this.state = BellState.AtBellList;
                }
                else if (nowUtc < this.leftListAtUtc)
                {
                    this.leftListAtUtc = nowUtc;
                }
                else if (nowUtc - this.leftListAtUtc >= SummonSettleDelay)
                {
                    this.state = BellState.RetainerOpen;
                }
                break;

            case BellState.RetainerOpen:
                if (!occupiedSummoningBell)
                    this.state = BellState.Away;
                else if (retainerListVisible)
                    this.state = BellState.AtBellList;
                break;
        }

        var closedRetainer = previous == BellState.RetainerOpen && this.state != BellState.RetainerOpen;
        var startingNewSummon =
            (previous != BellState.LeavingBellList && this.state == BellState.LeavingBellList)
            || (previous != BellState.RetainerOpen && this.state == BellState.RetainerOpen);
        return new RetainerBellTransition(this.IsRetainerOpen, closedRetainer, startingNewSummon);
    }
}
