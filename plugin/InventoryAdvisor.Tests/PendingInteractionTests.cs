using InventoryAdvisor;
using Xunit;

namespace InventoryAdvisor.Tests;

// Intent: interact.txt acts once, so that a bell cannot open on a later try after its writer has gone, and a
// refused try is reported once. Name, distance and return value are from a refusal in dalamud.log.
public sealed class PendingInteractionTests
{
    private static readonly DateTime Written = new(2026, 12, 22, 11, 23, 11, DateTimeKind.Utc);

    [Fact]
    public void A_refused_interaction_is_not_tried_again_and_is_reported_once()
    {
        var calls = 0;
        var interaction = new PendingInteraction();
        interaction.Begin("Summoning Bell", 11.3f, () => { calls++; return 801157147136; }, Written);

        var outcomes = new List<InteractionOutcome>();
        for (var second = 1; second <= 10; second++)
        {
            if (interaction.Check(Written.AddSeconds(second), occupied: false) is { } outcome)
                outcomes.Add(outcome);
        }

        Assert.Equal(1, calls);
        Assert.Equal(new InteractionOutcome(false, "Summoning Bell", 11.3f, 801157147136), Assert.Single(outcomes));
    }
}
