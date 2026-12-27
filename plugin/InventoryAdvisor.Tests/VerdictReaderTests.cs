using Xunit;

namespace InventoryAdvisor.Tests;

public sealed class VerdictReaderTests
{
    [Fact]
    public void Keep_refresh_is_read_after_a_temporary_lock_without_another_write()
    {
        // Live Keep QA found a sharing violation that hid the new advice until a second refresh.
        var dir = Directory.CreateTempSubdirectory();
        try
        {
            var path = Path.Combine(dir.FullName, "verdicts.json");
            var reader = new VerdictReader();
            const string kept = """{"verdicts":{"5106:nq":{"itemId":5106,"name":"Copper Ore","action":"KEEP"}}}""";
            File.WriteAllText(path, kept);
            using (File.Open(path, FileMode.Open, FileAccess.ReadWrite, FileShare.None))
                Assert.ThrowsAny<IOException>(() => reader.ReadChanged(path));

            Assert.Equal(kept, reader.ReadChanged(path));
            Assert.Null(reader.ReadChanged(path));
        }
        finally
        {
            dir.Delete(recursive: true);
        }
    }
}
