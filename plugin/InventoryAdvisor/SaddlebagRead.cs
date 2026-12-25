namespace InventoryAdvisor;

/// <summary>
/// Remembers whether the saddlebag has been read since login, for saddlebagLoaded in state.json.
/// The game's own flag cannot say so: it reports the saddlebag containers as loaded (IsLoaded) from login, with no items
/// in them until the saddlebag window opens. Plugins 0.11.4.0 and 0.11.5.0 trusted it, so an unread saddlebag looked empty.
/// No game calls here, so it can be checked without the game.
/// </summary>
public sealed class SaddlebagRead
{
    private bool read;

    /// <summary>
    /// Takes what is seen now and returns whether the saddlebag has been read since login. An open window proves a read
    /// even with no items. Items prove one when the window opened before the plugin was loaded.
    /// </summary>
    public bool Observe(bool windowOpen, bool hasItems)
    {
        this.read |= windowOpen || hasItems;
        return this.read;
    }

    /// <summary>Logged out: the next login starts with an unread saddlebag, whichever character it is.</summary>
    public void Reset() => this.read = false;
}
