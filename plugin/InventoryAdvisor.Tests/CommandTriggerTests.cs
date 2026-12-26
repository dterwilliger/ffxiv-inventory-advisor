using Xunit;

namespace InventoryAdvisor.Tests;

/// <summary>
/// command.txt cannot send chat, because a line sent to other players by a program is a risk for the player's account,
/// and every other command keeps working for the scripts and agents that use it.
/// </summary>
public sealed class CommandTriggerTests : IDisposable
{
    private readonly string folder = Directory.CreateTempSubdirectory("command-trigger-").FullName;
    private readonly List<string> sentToGame = [];

    private string CommandFile => Path.Combine(this.folder, "command.txt");

    public void Dispose() => Directory.Delete(this.folder, recursive: true);

    [Fact]
    public void Of_all_the_games_commands_exactly_the_chat_ones_are_refused()
    {
        string[] chat =
        [
            "/a", "/alliance", "/b", "/beginner",
            "/cwl", "/cwl1", "/cwl2", "/cwl3", "/cwl4", "/cwl5", "/cwl6", "/cwl7", "/cwl8",
            "/cwlinkshell", "/cwlinkshell1", "/cwlinkshell2", "/cwlinkshell3", "/cwlinkshell4",
            "/cwlinkshell5", "/cwlinkshell6", "/cwlinkshell7", "/cwlinkshell8",
            "/dice", "/em", "/emote", "/fc", "/freecompany",
            "/l", "/l1", "/l2", "/l3", "/l4", "/l5", "/l6", "/l7", "/l8",
            "/linkshell", "/linkshell1", "/linkshell2", "/linkshell3", "/linkshell4",
            "/linkshell5", "/linkshell6", "/linkshell7", "/linkshell8",
            "/n", "/novice", "/p", "/party", "/pt", "/pvpteam", "/qchat", "/quickchat", "/r", "/random", "/reply",
            "/s", "/say", "/sh", "/shout", "/t", "/tell", "/y", "/yell",
        ];
        var trigger = this.Trigger("en");

        var refused = GameCommands("en").SelectMany(names => names).Distinct()
            .Where(name => this.Drop(trigger, $"{name} hello").Ran == null);

        Assert.Equal(chat, refused.Order(StringComparer.Ordinal));
        Assert.DoesNotContain(this.sentToGame, line => chat.Contains(line.Split(' ')[0]));
    }

    [Theory]
    [InlineData("de", "/sagen Hallo")]
    [InlineData("de", "/flüstern Fixture Character@Moogle Hallo")]
    [InlineData("de", "/gr Hallo")]
    [InlineData("de", "/say Hallo")]
    [InlineData("fr", "/murmurer Fixture Character@Moogle salut")]
    [InlineData("fr", "/cl salut")]
    [InlineData("fr", "/s salut")]
    public void Chat_is_refused_by_its_translated_names_too(string language, string line)
    {
        var result = this.Drop(this.Trigger(language), line);

        Assert.NotNull(result.Refused);
        Assert.Empty(this.sentToGame);
    }

    [Theory]
    [InlineData("/SAY hello")]
    [InlineData("  /say hello\r\n")]
    [InlineData("/say\u3000hello")]
    [InlineData("/p")]
    [InlineData("/logdump\n/say hello")]
    [InlineData("/ hello")]
    [InlineData("hello")]
    public void Chat_is_refused_however_it_is_written(string contents)
    {
        var result = this.Drop(this.Trigger("en"), contents);

        Assert.NotNull(result.Refused);
        Assert.Empty(this.sentToGame);
    }

    /// <summary>Lines agents sent through command.txt, from the game's log and their guides, and /echo, which nobody else sees.</summary>
    [Theory]
    [InlineData("/logdump")]
    [InlineData("/invadvisor verdicts on")]
    [InlineData("/snd run dt_reprice_item")]
    [InlineData("/callback SelectString true 5")]
    [InlineData("/saddlebag")]
    [InlineData("/automove on")]
    [InlineData("/facetarget")]
    [InlineData("/target \"Summoning Bell\"")]
    [InlineData("/teleport Gold Saucer")]
    [InlineData("/gaction \"Desynthesis\"")]
    [InlineData("/mastervolume 0")]
    [InlineData("/logout")]
    [InlineData("/shutdown")]
    [InlineData("/echo done")]
    public void Commands_agents_use_reach_the_game_unchanged(string line)
    {
        var result = this.Drop(this.Trigger("en"), line + Environment.NewLine);

        Assert.Equal(new CommandTriggerResult(line, null), result);
        Assert.Equal([line], this.sentToGame);
    }

    [Fact]
    public void A_refusal_names_the_command_but_not_the_message()
    {
        var result = this.Drop(this.Trigger("en"), "/tell Fixture Character@Moogle meet me at the bell");

        Assert.Equal("/tell sends chat to other players, which this file never does", result.Refused);
    }

    [Fact]
    public void Nothing_runs_while_the_games_command_list_cannot_be_read()
    {
        var trigger = new CommandTrigger(this.CommandFile, () => throw new IOException("no sheet"), this.sentToGame.Add);

        Assert.Throws<IOException>(() => this.Drop(trigger, "/sagen Hallo"));
        Assert.Empty(this.sentToGame);
        Assert.False(File.Exists(this.CommandFile));
    }

    private CommandTrigger Trigger(string language) =>
        new(this.CommandFile, () => GameCommands(language), this.sentToGame.Add);

    private CommandTriggerResult Drop(CommandTrigger trigger, string contents)
    {
        File.WriteAllText(this.CommandFile, contents);
        var result = trigger.Poll();
        Assert.NotNull(result);
        Assert.False(File.Exists(this.CommandFile), "command.txt is deleted once taken");
        Assert.Null(trigger.Poll());
        return result;
    }

    private static IEnumerable<string[]> GameCommands(string language) =>
        File.ReadLines(Path.Combine(AppContext.BaseDirectory, "text-commands.tsv"))
            .Select(line => line.Split('\t'))
            .Where(cells => cells[0] == language)
            .Select(cells => cells[1..].Where(name => name.Length > 0).ToArray());
}
