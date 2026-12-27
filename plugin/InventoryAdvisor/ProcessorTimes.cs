using System.Runtime.InteropServices;

namespace InventoryAdvisor;

/// <summary>The PC's processor time since it started, over all cores, in 100-nanosecond units.</summary>
internal readonly record struct ProcessorTimes(long Idle, long Total)
{
    /// <summary>Null when the system does not say, such as outside Windows.</summary>
    public static ProcessorTimes? Read()
    {
        try
        {
            // Windows counts idle time inside the kernel figure too.
            return GetSystemTimes(out var idle, out var kernel, out var user)
                ? new ProcessorTimes(idle, kernel + user)
                : null;
        }
        catch (Exception ex) when (ex is DllNotFoundException or EntryPointNotFoundException)
        {
            return null;
        }
    }

    /// <summary>The share of all cores in use between two readings, 0 to 1, or null when it cannot be told.</summary>
    public static double? BusyShare(ProcessorTimes? from, ProcessorTimes? to) =>
        from is { } start && to is { } end && end.Total > start.Total
            ? Math.Clamp(1 - ((double)(end.Idle - start.Idle) / (end.Total - start.Total)), 0, 1)
            : null;

    [DllImport("kernel32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetSystemTimes(out long idleTime, out long kernelTime, out long userTime);
}
