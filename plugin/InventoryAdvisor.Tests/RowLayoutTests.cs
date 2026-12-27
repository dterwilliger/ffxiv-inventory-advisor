using Xunit;

namespace InventoryAdvisor.Tests;

/// <summary>
/// No text of a window row may cover another, down to the window's narrowest 340 pixels. Widths are
/// those of the window's 17 pixel font: "35 free" 52, "1 to move" 58.
/// </summary>
public sealed class RowLayoutTests
{
    private const float Free = 52, Rest = 58, Gap = 17;

    [Fact]
    public void Counts_never_touch_each_other_the_name_or_the_edge()
    {
        for (var right = 300f; right <= 900; right++)
        for (var nameEnd = 40f; nameEnd <= 260; nameEnd += 5)
        {
            var at = RowLayout.Counts(nameEnd, right, Free, Rest, Gap);

            Assert.True(at.Free >= 0 && at.Free + Free + Gap <= at.Rest && at.Rest + Rest <= right, $"{at} in {right}");
            Assert.True(at.Under || nameEnd + Gap <= at.Free, $"The name's end at {nameEnd} runs into {at}.");
        }
    }

    // "Armoury soul crystals" ends at 158 and a 20-letter retainer name with its age at 211.
    [Theory]
    [InlineData(308, 158, false)]
    [InlineData(308, 211, true)]
    [InlineData(388, 211, false)]
    public void Counts_leave_the_names_line_only_when_the_name_needs_it(float right, float nameEnd, bool under)
    {
        Assert.Equal(under, RowLayout.Counts(nameEnd, right, Free, Rest, Gap).Under);
    }

    [Fact]
    public void Without_anything_to_remove_the_free_slots_stand_at_the_edge()
    {
        Assert.Equal(300 - Free, RowLayout.Counts(100, 300, Free, 0, Gap).Free);
    }
}
