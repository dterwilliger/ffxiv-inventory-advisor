using System.Diagnostics.CodeAnalysis;

namespace InventoryAdvisor;

/// <summary>
/// Decides, once per poll, whether the retainer or saddlebag key read from the game is a new open (#9).
/// When a retainer is dismissed back to the bell list she stops reading as active for about one poll, then reads as
/// active again while the list stays up. So a change away from a retainer is held for one poll: if the next poll reads
/// the same retainer again, nothing opened. Before this, in plugin 0.9.1.0, each dismissal logged the saddlebag and then
/// the dismissed retainer as "captured on open".
/// No game calls here, so it can be checked without the game.
/// </summary>
public sealed class TransientOpens
{
    private string? current;
    private bool held;

    /// <summary>
    /// Takes this poll's key (null when neither a retainer nor the saddlebag is open) and returns true when it is a new
    /// open that should be saved now.
    /// </summary>
    public bool Observe([NotNullWhen(true)] string? key)
    {
        if (key == this.current)
        {
            this.held = false;
            return false;
        }

        if (!this.held && this.current != null && this.current.StartsWith("retainer:", StringComparison.Ordinal))
        {
            this.held = true;
            return false;
        }

        this.held = false;
        this.current = key;
        return key != null;
    }

    /// <summary>The save for the key just opened read another retainer's items: treat the next poll's key as new.</summary>
    public void Retry()
    {
        this.current = null;
        this.held = false;
    }

    /// <summary>The open retainer was dismissed; forget it so reopening the same retainer counts as a new open.</summary>
    public void ClearRetainer()
    {
        if (this.current != null && this.current.StartsWith("retainer:", StringComparison.Ordinal))
        {
            this.current = null;
            this.held = false;
        }
    }
}
