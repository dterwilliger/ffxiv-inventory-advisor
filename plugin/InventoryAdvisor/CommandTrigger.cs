namespace InventoryAdvisor;

/// <summary>What became of a command.txt: the line that ran, or why it was not run.</summary>
public sealed record CommandTriggerResult(string? Ran, string? Refused);

/// <summary>
/// command.txt: runs the one text command in it, unless that command would put a line in other players' chat.
/// A program that talks to other players puts the player's account at risk, so no setting turns this off.
/// No game calls here, so it can be checked without the game.
/// </summary>
public sealed class CommandTrigger
{
    // Everything that writes in other players' chat: messages, quick chat, custom emote text and dice rolls.
    // Not here: /echo, which only the player sees, and emotes such as /wave, whose words are the game's own.
    // Every client language accepts these names. Short names and translations come from the game's command list,
    // because the same short name differs by language: /cl is free company chat in French and clears the log in English.
    private static readonly string[] ChatCommands =
    [
        "/say", "/yell", "/shout", "/tell", "/reply", "/party", "/alliance", "/freecompany", "/pvpteam", "/beginner",
        "/linkshell", "/linkshell1", "/linkshell2", "/linkshell3", "/linkshell4",
        "/linkshell5", "/linkshell6", "/linkshell7", "/linkshell8",
        "/cwlinkshell", "/cwlinkshell1", "/cwlinkshell2", "/cwlinkshell3", "/cwlinkshell4",
        "/cwlinkshell5", "/cwlinkshell6", "/cwlinkshell7", "/cwlinkshell8",
        "/quickchat", "/emote", "/dice", "/random",
    ];

    private readonly string path;
    private readonly Action<string> run;
    private readonly Lazy<HashSet<string>> chatNames;

    /// <param name="path">Where command.txt appears.</param>
    /// <param name="gameCommands">The names of each of the game's text commands, in the client's language.</param>
    /// <param name="run">Runs a line as if it was typed.</param>
    public CommandTrigger(string path, Func<IEnumerable<string[]>> gameCommands, Action<string> run)
    {
        this.path = path;
        this.run = run;
        this.chatNames = new Lazy<HashSet<string>>(() =>
        {
            var names = new HashSet<string>(ChatCommands, StringComparer.OrdinalIgnoreCase);
            foreach (var command in gameCommands())
            {
                if (command.Any(name => ChatCommands.Contains(name, StringComparer.OrdinalIgnoreCase)))
                    names.UnionWith(command.Where(name => name.Length > 0));
            }

            return names;
        });
    }

    /// <summary>
    /// Takes command.txt if there is one, deletes it and runs or refuses its line. Null when there is no file.
    /// Throws, with nothing run, when the game's command list cannot be read: chat could not be told apart then.
    /// </summary>
    public CommandTriggerResult? Poll()
    {
        if (!File.Exists(this.path))
            return null;

        var line = File.ReadAllText(this.path).Trim();
        File.Delete(this.path);

        var name = new string(line.TakeWhile(c => !char.IsWhiteSpace(c)).ToArray());
        // A second line would reach the game unchecked, so a file holding one is refused whole.
        if (!name.StartsWith('/') || name.Length == 1 || line.Any(char.IsControl))
            return new CommandTriggerResult(null, $"not a text command: {line}");

        // The message itself stays out of the log.
        if (this.chatNames.Value.Contains(name))
            return new CommandTriggerResult(null, $"{name} sends chat to other players, which this file never does");

        this.run(line);
        return new CommandTriggerResult(line, null);
    }
}
