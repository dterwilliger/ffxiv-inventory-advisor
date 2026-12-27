namespace InventoryAdvisor;

/// <summary>Where a place's two counts start. Under is set when the name reaches them, so they take a second line.</summary>
internal readonly record struct CountColumns(float Free, float Rest, bool Under);

/// <summary>
/// Places a line's texts by their measured widths, in the window's own pixels, so that none covers
/// another at any window width or font size.
/// </summary>
internal static class RowLayout
{
    /// <summary>
    /// freeWidth and restWidth are the widest of every row, which keeps the counts in columns; nameEnd is
    /// this row's own.
    /// </summary>
    public static CountColumns Counts(float nameEnd, float right, float freeWidth, float restWidth, float gap)
    {
        var rest = right - restWidth;
        var free = rest - freeWidth - (restWidth > 0 ? gap : 0);
        return new CountColumns(free, rest, Under: !FitsBeside(nameEnd, free, gap));
    }

    public static bool FitsBeside(float nameEnd, float start, float gap) => nameEnd + gap <= start;
}
