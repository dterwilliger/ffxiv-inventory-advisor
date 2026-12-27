using System.Text.Json;
using System.Text.Json.Serialization;

namespace InventoryAdvisor;

/// <summary>Root object written to state.json. Property names are serialized in camelCase.</summary>
public sealed class StateFile
{
    // Kinds and amounts are copied as written: the advisor checks their shape.
    private sealed record KeepAnswers(List<uint> Keep, JsonElement? Kinds, JsonElement? Amounts);

    internal void ReadAnswers(
        JsonSerializerOptions options,
        Action<Exception, string> warn,
        string? appDataOverride = null,
        string? homeOverride = null)
    {
        var keep = Read<KeepAnswers>("keep.json");
        this.Keep = keep?.Keep ?? [];
        this.KeepKinds = keep?.Kinds;
        this.KeepAmounts = keep?.Amounts;
        var glamour = Read<LookAnswers>("glamour.json");
        this.Glamour = new LookAnswers(glamour?.Yes ?? [], glamour?.No ?? []);

        T? Read<T>(string name) where T : class
        {
            // Match advisor.layout.user_file independently for each file, including pre-migration installs.
            var home = homeOverride ?? Environment.GetEnvironmentVariable("USERPROFILE") ?? Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            var appData = appDataOverride ?? Environment.GetEnvironmentVariable("APPDATA") ?? Path.Combine(home, "AppData", "Roaming");
            var current = Path.Combine(appData, "ffxiv-advisor", name);
            var legacy = Path.Combine(home, ".config", "ffxiv-advisor", name);
            var path = File.Exists(current) ? current : legacy;
            try
            {
                return File.Exists(path) ? JsonSerializer.Deserialize<T>(File.ReadAllText(path), options) : null;
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException)
            {
                warn(ex, name);
                return null;
            }
        }
    }

    public List<uint> Keep { get; set; } = new();
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public JsonElement? KeepKinds { get; set; }
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public JsonElement? KeepAmounts { get; set; }
    public LookAnswers Glamour { get; set; } = new();
    public int Version { get; set; } = 1;
    public string WrittenAt { get; set; } = string.Empty;
    public string? GameVersion { get; set; }
    public string DalamudVersion { get; set; } = string.Empty;
    public CharacterInfo Character { get; set; } = new();
    public List<ItemEntry> Inventory { get; set; } = new();
    /// <summary>
    /// Whether the chocobo saddlebag has been read since login (see <see cref="SaddlebagRead"/>).
    /// Distinguishes an unread saddlebag from one that was opened and is empty.
    /// </summary>
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public bool? SaddlebagLoaded { get; set; }
    public Dictionary<string, RetainerRecord> Retainers { get; set; } = new();
    public List<uint> CompletedRecipes { get; set; } = new();
    public List<uint> GatheredItems { get; set; } = new();
    public List<uint> CaughtFish { get; set; } = new();
    public List<uint> UnlockedMounts { get; set; } = new();
    public List<uint> UnlockedMinions { get; set; } = new();
    public List<uint> UnlockedOrchestrion { get; set; } = new();
    /// <summary>SecretRecipeBook row ids (master recipe books) the character has unlocked.</summary>
    public List<uint> UnlockedSecretRecipeBooks { get; set; } = new();
    /// <summary>ClassJob abbreviation (e.g. "CRP", "WHM") to level, for every class/job with level > 0.</summary>
    public Dictionary<string, int> JobLevels { get; set; } = new();
    /// <summary>Same levels keyed by ClassJob row id, for machine use.</summary>
    public Dictionary<uint, int> JobLevelsById { get; set; } = new();
    /// <summary>Every gearset that exists, with its non-empty item slots.</summary>
    public List<GearsetRecord> Gearsets { get; set; } = new();
    /// <summary>
    /// Armoire contents as last seen loaded. The game only loads the armoire when it is used at an inn, so this is
    /// the last snapshot for this character (kept in stored.json across sessions); null when never seen.
    /// </summary>
    public StoredRecord? Armoire { get; set; }
    /// <summary>
    /// Glamour dresser contents as last seen loaded. The game loads it when the dresser is opened and clears it on a
    /// zone change, so this is the last snapshot for this character (kept in stored.json); null when never seen.
    /// Outfit sets appear as the outfit item's own id (see the MirageStoreSetItem sheet).
    /// </summary>
    public StoredRecord? GlamourDresser { get; set; }
    /// <summary>
    /// The game's own "Equip Recommended Gear" picks per class/job abbreviation (RecommendEquipModule), taken
    /// when the armoury chest or equipped gear changes, or on /invadvisor recommend. The game only looks at the
    /// armoury chest and equipped gear. Kept per character in stored.json.
    /// </summary>
    public Dictionary<string, RecommendationRecord> Recommended { get; set; } = new();
    /// <summary>
    /// Items that teach something when used (minions, mounts, cards, orchestrion rolls, emotes, ...), keyed by item id:
    /// true when this character has learned it already (#12). Covers held items and every item a recipe makes from a
    /// held item. Items that teach nothing are left out.
    /// </summary>
    public Dictionary<uint, bool> UnlockItems { get; set; } = new();
    /// <summary>Grand Company and desynthesis unlock, for the expert delivery and desynthesis steps.</summary>
    public ProgressInfo Progress { get; set; } = new();
    /// <summary>Names of the optional sections that threw while being collected (empty when everything worked).</summary>
    public List<string> Errors { get; set; } = new();
}

public sealed class ProgressInfo
{
    /// <summary>GrandCompany row id: 0 none, 1 Maelstrom, 2 Order of the Twin Adder, 3 Immortal Flames.</summary>
    public int GrandCompany { get; set; }
    /// <summary>Rank in the current Grand Company (GrandCompanyRank row). Expert delivery needs 6 or higher.</summary>
    public int GrandCompanyRank { get; set; }
    /// <summary>Quest 65688 "Gone to Pieces" is complete, which unlocks desynthesis.</summary>
    public bool DesynthesisUnlocked { get; set; }
}

public sealed class CharacterInfo
{
    public string Name { get; set; } = string.Empty;
    /// <summary>Home world name.</summary>
    public string World { get; set; } = string.Empty;
    /// <summary>World the character is currently on (differs from World when travelling).</summary>
    public string CurrentWorld { get; set; } = string.Empty;
    public ulong ContentId { get; set; }
    /// <summary>Level of the class/job currently equipped (unsynced).</summary>
    public int Level { get; set; }
    /// <summary>ClassJob abbreviation of the class/job currently equipped, e.g. "BSM".</summary>
    public string ClassJob { get; set; } = string.Empty;
}

public sealed class GearsetRecord
{
    /// <summary>Gearset slot index (0-based; the in-game number is id + 1).</summary>
    public int Id { get; set; }
    public string Name { get; set; } = string.Empty;
    /// <summary>ClassJob abbreviation the gearset is for.</summary>
    public string ClassJob { get; set; } = string.Empty;
    /// <summary>Only slots with an item are listed.</summary>
    public List<GearsetItemRecord> Items { get; set; } = new();
}

public sealed class GearsetItemRecord
{
    /// <summary>RaptureGearsetModule.GearsetItemIndex enum name: MainHand, OffHand, Head, Body, Hands, Belt, Legs, Feet, Ears, Neck, Wrists, RingRight, RingLeft, SoulStone.</summary>
    public string Slot { get; set; } = string.Empty;
    /// <summary>Base Item row id (HQ offset stripped).</summary>
    public uint ItemId { get; set; }
    public bool Hq { get; set; }
}

public sealed class ItemEntry
{
    /// <summary>Dalamud.Game.Inventory.GameInventoryType enum name, e.g. "Inventory1", "ArmoryMainHand", "RetainerPage3".</summary>
    public string Container { get; set; } = string.Empty;
    public int Slot { get; set; }
    public uint ItemId { get; set; }
    public int Quantity { get; set; }
    public bool Hq { get; set; }
    public bool Collectable { get; set; }
    /// <summary>Raw SpiritbondOrCollectability value: spiritbond (0-10000) for gear, collectability for collectables.</summary>
    public uint Spiritbond { get; set; }
    /// <summary>0-30000; 30000 is 100% condition.</summary>
    public uint Condition { get; set; }
    public uint GlamourId { get; set; }
    public List<int> Stains { get; set; } = new();
    /// <summary>Only melded slots (materia id != 0) are listed.</summary>
    public List<MateriaEntry> Materia { get; set; } = new();
    /// <summary>Asking price per unit for RetainerMarket listings (0.10.0.0, #14); omitted on other containers.</summary>
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public ulong? Price { get; set; }
}

public sealed class MateriaEntry
{
    public int Id { get; set; }
    public int Grade { get; set; }
}

public sealed class StoredRecord
{
    /// <summary>When the contents were last read loaded (UTC, ISO 8601).</summary>
    public string SeenAt { get; set; } = string.Empty;
    /// <summary>
    /// Armoire only (0.9.0.0, #42): the read covered every Cabinet row, so it is the whole armoire.
    /// False for snapshots kept from before 0.9.0.0, which cannot be told from a partial read.
    /// </summary>
    public bool Complete { get; set; }
    public List<StoredItem> Items { get; set; } = new();
}

public sealed class StoredItem
{
    /// <summary>Base Item row id (HQ offset stripped).</summary>
    public uint ItemId { get; set; }
    public bool Hq { get; set; }
    /// <summary>
    /// For an outfit glamour in the dresser (a MirageStoreSetItem row): which of its slots hold a piece, as
    /// MirageStoreSetItem column indices (0 MainHand ... 10 Ring). Since 7.4 an outfit can be partial. Null
    /// for single items.
    /// </summary>
    public List<int>? OutfitSlots { get; set; }
}

/// <summary>What stored.json keeps per character (keyed by content id).</summary>
public sealed class StoredState
{
    public StoredRecord? Armoire { get; set; }
    public StoredRecord? GlamourDresser { get; set; }
    public Dictionary<string, RecommendationRecord> Recommended { get; set; } = new();
}

public sealed class RecommendationRecord
{
    /// <summary>When the game computed it (UTC, ISO 8601).</summary>
    public string ComputedAt { get; set; } = string.Empty;
    /// <summary>The level the game computed it for.</summary>
    public int Level { get; set; }
    public List<RecommendedItem> Items { get; set; } = new();
}

public sealed class RecommendedItem
{
    /// <summary>MainHand, OffHand, Head, Body, Hands, Waist, Legs, Feet, Ears, Neck, Wrists, RingLeft, RingRight, SoulCrystal.</summary>
    public string Slot { get; set; } = string.Empty;
    /// <summary>Base Item row id (HQ offset stripped).</summary>
    public uint ItemId { get; set; }
    public bool Hq { get; set; }
    /// <summary>InventoryType name of the container the game picked it from, e.g. "ArmoryHead", "EquippedItems".</summary>
    public string Container { get; set; } = string.Empty;
    public int ContainerSlot { get; set; }
}

public sealed class RetainerRecord
{
    public string Name { get; set; } = string.Empty;
    public string SeenAt { get; set; } = string.Empty;
    /// <summary>Retainer's ClassJob abbreviation (e.g. "WHM", "BTN", "FSH"), from RetainerManager (0.10.0.0, #14).</summary>
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? ClassJob { get; set; }
    /// <summary>Retainer's current level (0.10.0.0, #14).</summary>
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public int? Level { get; set; }
    /// <summary>Active RetainerTask row id, or 0 when idle (0.10.0.0, #14).</summary>
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public uint? VentureId { get; set; }
    /// <summary>UTC ISO 8601 timestamp when the active venture completes, or null when idle (0.10.0.0, #14).</summary>
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? VentureComplete { get; set; }
    /// <summary>Number of items currently listed on the market board (0-20), from RetainerManager (0.10.0.0, #14).</summary>
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public int? MarketItemCount { get; set; }
    /// <summary>Gil held by the retainer, from RetainerManager (0.10.0.0, #14).</summary>
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public ulong? Gil { get; set; }
    public List<ItemEntry> Items { get; set; } = new();
}

/// <summary>Plugin settings persisted in config.json next to state.json (Refs #15, #3).</summary>
public sealed class PluginConfig
{
    /// <summary>
    /// Opt-in gate for the file-based automation triggers (open_recipe.txt, interact.txt, command.txt, login.txt).
    /// Off by default so a fresh install is strictly read-only.
    /// </summary>
    public bool EnableAutomationTriggers { get; set; }

    /// <summary>
    /// Whether to draw the one-line advisor verdict beside the cursor when hovering an item (#16).
    /// On by default; shows nothing when verdicts.json is missing or the item has no verdict.
    /// </summary>
    public bool ShowHoverVerdicts { get; set; } = true;

    /// <summary>
    /// Whether pressing Refresh looks up market prices on Universalis.
    /// On by default; when off, the packed advisor runs with --no-market.
    /// </summary>
    public bool LookUpMarketPrices { get; set; } = true;

    /// <summary>True once the window has opened automatically on first install.</summary>
    public bool WelcomeWindowShown { get; set; }
}

/// <summary>Root object read from verdicts.json written by the advisor (#16).</summary>
public sealed class VerdictsFile
{
    public int Version { get; set; } = 1;
    public string? AdvisorVersion { get; set; }
    public string WrittenAt { get; set; } = string.Empty;
    /// <summary>Null when the file has no verdicts map, which is not an advice file.</summary>
    public Dictionary<string, VerdictEntry>? Verdicts { get; set; }
    /// <summary>Content id of the character the advice is for; absent in files from older advisors.</summary>
    public string? CharacterContentId { get; set; }
    /// <summary>Keys of held items the advisor says nothing about on purpose. Null in files from older advisors.</summary>
    public HashSet<string>? Silent { get; set; }
    /// <summary>Crafting log recipes that can be made from what is held. Null in files from older advisors.</summary>
    public List<ReadyRecipe>? Recipes { get; set; }
}

public sealed class VerdictEntry
{
    public int Quantity { get; set; }
    public List<string> Where { get; set; } = new();
    public uint ItemId { get; set; }
    public bool Hq { get; set; }
    public string Name { get; set; } = string.Empty;
    public string Action { get; set; } = string.Empty;
    public string Summary { get; set; } = string.Empty;
    public ulong? MarketMin { get; set; }
    /// <summary>Null in files from older advisors, which fall back to Action.</summary>
    public bool? AskLook { get; set; }
    /// <summary>The few words the hover shows. Null in files from older advisors, which fall back to Summary.</summary>
    public string? Line { get; set; }
    /// <summary>The item's decision: safe, move, ask or keep.</summary>
    public string? Remove { get; set; }
    /// <summary>One per held copy. Null in files from older advisors, which mark nothing safe.</summary>
    public List<VerdictStack>? Stacks { get; set; }
    /// <summary>The proof covers the item itself, so any stack of it is safe, moved or not.</summary>
    public bool AnyCopy { get; set; }
}

public sealed class VerdictStack
{
    public string Container { get; set; } = string.Empty;
    public int Slot { get; set; }
    public int Amount { get; set; }
    public string Decision { get; set; } = string.Empty;
    public string? Retainer { get; set; }
    /// <summary>Where the game shows it, such as "tab 2, 14"; absent when no order is saved.</summary>
    public string? At { get; set; }
    /// <summary>For a move: the place that takes it.</summary>
    public string? To { get; set; }
    /// <summary>This copy's own reason, only where the copies differ.</summary>
    public string? Line { get; set; }
}

public sealed class ReadyRecipe
{
    public uint RecipeId { get; set; }
    public string Name { get; set; } = string.Empty;
    public string Job { get; set; } = string.Empty;
    public int Level { get; set; }
    public List<RecipeNeed> Needs { get; set; } = new();
    /// <summary>The minimum no saved gearset for the job meets; empty when one does or none is saved.</summary>
    public string TooLow { get; set; } = string.Empty;
}

public sealed class RecipeNeed
{
    public string Item { get; set; } = string.Empty;
    public int Quantity { get; set; }
    /// <summary>The place to fetch it from, when the bags are short.</summary>
    public string? From { get; set; }
    /// <summary>It is crafted on the way.</summary>
    public bool Make { get; set; }
}

public sealed record LookAnswers(List<uint> Yes, List<uint> No)
{
    public LookAnswers() : this([], []) { }
}
