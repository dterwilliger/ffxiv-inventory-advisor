using System.Text.Json;
using Xunit;

namespace InventoryAdvisor.Tests;

// The approved hover line, Daniel, 2026-12-26: a few words, the age only past a day, and an item the
// advisor has not seen says so.
public sealed class HoverLineTests
{
    private const string Json = """
    {
      "version": 1,
      "writtenAt": "2026-12-26T20:00:00Z",
      "verdicts": {
        "5106:nq": { "itemId": 5106, "name": "Copper Ore", "action": "KEEP", "summary": "Keep: 1 recipe you have not made needs 1 of your 9.", "line": "Keep: recipes need 1 of 9" },
        "5825:nq": { "itemId": 5825, "name": "Allagan Silver Piece", "action": "VENDOR", "summary": "Sell to a shop: 25 gil" }
      },
      "silent": ["4551:nq"]
    }
    """;

    private static readonly DateTime Written = new(2026, 12, 26, 20, 0, 0, DateTimeKind.Utc);

    private static VerdictsFile Parsed() =>
        JsonSerializer.Deserialize<VerdictsFile>(Json, new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.CamelCase })!;

    [Theory]
    [InlineData("5106:nq", 24, "Keep: recipes need 1 of 9")]
    [InlineData("5106:nq", 49, "Keep: recipes need 1 of 9 (2d ago)")]
    [InlineData("5825:nq", 1, "Sell to a shop: 25 gil")]   // a file from an older advisor has no line
    public void Shows_the_short_line_and_an_age_only_past_a_day(string key, int hoursLater, string expected) =>
        Assert.Equal(expected, HoverLine.Text(Parsed().Verdicts![key], Written, Written.AddHours(hoursLater)));

    [Theory]
    [InlineData(5111u, "5111:nq", true)]
    [InlineData(4551u, "4551:nq", false)]   // the advisor is silent about it on purpose
    [InlineData(8u, "8:nq", false)]         // a crystal
    public void An_item_without_advice_is_new_unless_the_advisor_left_it_silent(uint itemId, string key, bool isNew) =>
        Assert.Equal(isNew, HoverLine.IsNew(itemId, key, Parsed().Silent));

    [Fact]
    public void A_file_from_an_older_advisor_calls_nothing_new() =>
        Assert.False(HoverLine.IsNew(5111, "5111:nq", null));
}
