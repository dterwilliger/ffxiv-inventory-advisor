namespace InventoryAdvisor;

internal sealed class VerdictReader
{
    private (DateTime Written, long Length)? lastRead;

    public void Reset() => this.lastRead = null;

    public string? ReadChanged(string path)
    {
        var info = new FileInfo(path);
        var stamp = (info.LastWriteTimeUtc, info.Length);
        if (stamp == this.lastRead)
            return null;

        // A sharing violation must leave this version unread so the next regular poll can pick it up.
        using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
        using var reader = new StreamReader(stream);
        var json = reader.ReadToEnd();
        this.lastRead = stamp;
        return json;
    }
}
