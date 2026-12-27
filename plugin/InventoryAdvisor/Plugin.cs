using System.Collections.Concurrent;
using System.Globalization;
using System.Numerics;
using System.Text.Json;
using Dalamud.Bindings.ImGui;
using Dalamud.Game.ClientState.Conditions;
using Dalamud.Game.Command;
using Dalamud.Game.Inventory;
using Dalamud.Interface.Windowing;
using Dalamud.Plugin;
using Dalamud.Plugin.Services;
using FFXIVClientStructs.FFXIV.Client.Game;
using FFXIVClientStructs.FFXIV.Client.Game.UI;
using FFXIVClientStructs.FFXIV.Client.UI;
using FFXIVClientStructs.FFXIV.Client.UI.Agent;
using FFXIVClientStructs.FFXIV.Client.UI.Misc;
using FFXIVClientStructs.FFXIV.Component.GUI;
using Lumina.Excel.Sheets;
using Bounds = FFXIVClientStructs.FFXIV.Common.Math.Bounds;

namespace InventoryAdvisor;

public sealed unsafe class Plugin : IDalamudPlugin
{
    /// <summary>Minimum time between automatic writes of state.json.</summary>
    private const int WriteIntervalSeconds = 30;

    private const string CommandName = "/invadvisor";
    /// <summary>The command before 0.12.0.0, kept because scripts send it through command.txt.</summary>
    private const string OldCommandName = "/logdump";
    private const string ChatTag = "Inventory Advisor";
    private const string StateFileName = "state.json";
    private const string RetainersFileName = "retainers.json";
    private const string StoredFileName = "stored.json";
    private const string ConfigFileName = "config.json";
    private const string VerdictsFileName = "verdicts.json";
    private const uint DesynthesisQuest = 65688;   // "Gone to Pieces": unlocks desynthesis (AutoRetainer checks the same id)

    private static readonly GameInventoryType[] PlayerContainers =
    [
        GameInventoryType.Inventory1, GameInventoryType.Inventory2,
        GameInventoryType.Inventory3, GameInventoryType.Inventory4,
        GameInventoryType.EquippedItems,
        GameInventoryType.Currency, GameInventoryType.Crystals, GameInventoryType.KeyItems,
        GameInventoryType.ArmoryOffHand, GameInventoryType.ArmoryHead, GameInventoryType.ArmoryBody,
        GameInventoryType.ArmoryHands, GameInventoryType.ArmoryWaist, GameInventoryType.ArmoryLegs,
        GameInventoryType.ArmoryFeets, GameInventoryType.ArmoryEar, GameInventoryType.ArmoryNeck,
        GameInventoryType.ArmoryWrist, GameInventoryType.ArmoryRings, GameInventoryType.ArmorySoulCrystal,
        GameInventoryType.ArmoryMainHand,
        GameInventoryType.SaddleBag1, GameInventoryType.SaddleBag2,
        GameInventoryType.PremiumSaddleBag1, GameInventoryType.PremiumSaddleBag2,
    ];

    private static readonly GameInventoryType[] RetainerContainers =
    [
        GameInventoryType.RetainerPage1, GameInventoryType.RetainerPage2, GameInventoryType.RetainerPage3,
        GameInventoryType.RetainerPage4, GameInventoryType.RetainerPage5, GameInventoryType.RetainerPage6,
        GameInventoryType.RetainerPage7,
        GameInventoryType.RetainerEquippedItems, GameInventoryType.RetainerMarket,
        GameInventoryType.RetainerCrystals, GameInventoryType.RetainerGil,
    ];

    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        WriteIndented = true,
    };

    /// <summary>config.json is written by hand too, so its property names are matched in any case.</summary>
    private static readonly JsonSerializerOptions ConfigJsonOptions = new(JsonOptions) { PropertyNameCaseInsensitive = true };

    private readonly IDalamudPluginInterface pluginInterface;
    private readonly IFramework framework;
    private readonly IClientState clientState;
    private readonly IObjectTable objectTable;
    private readonly IPlayerState playerState;
    private readonly IUnlockState unlockState;
    private readonly IGameInventory gameInventory;
    private readonly IDataManager dataManager;
    private readonly ICommandManager commandManager;
    private readonly IChatGui chatGui;
    private readonly ICondition condition;
    private readonly IGameGui gameGui;
    private readonly IPluginLog log;

    private readonly string configDirectory;
    private readonly string pluginDirectory;
    private readonly string pluginVersion;
    private readonly string statePath;
    private readonly string retainersPath;
    private readonly string storedPath;
    private readonly string configPath;
    private readonly string verdictsPath;
    private readonly VerdictOverlay verdictOverlay;
    private readonly AdvisorRefreshRunner refreshRunner;
    private readonly CommandTrigger commandTrigger;
    private readonly ConcurrentQueue<(bool IsError, string Message)> pendingChatMessages = new();
    private volatile bool answersChanged;
    private volatile RefreshSnapshot? refreshToAnnounce;
    private readonly LowBagWarning lowBags = new();
    private DateTime lastBagPollUtc = DateTime.MinValue;
    private (DateTime AtUtc, IReadOnlyList<PlaceRow> Rows) rows = (DateTime.MinValue, []);
    private (bool LookUpMarketPrices, bool AnnounceInChat, ItemAnswer? Answer)? pendingRefresh;
    private PluginConfig config = new();
    private readonly WindowSystem windows = new("InventoryAdvisor");
    private readonly StatusWindow statusWindow;

    /// <summary>The last state.json written, for the window. Replaced whole, as the write is off-thread.</summary>
    private volatile SavedSnapshot? lastSaved;

    private sealed record SavedSnapshot(
        DateTime AtUtc,
        int Items,
        ulong ContentId,
        HashSet<uint> Kept,
        HashSet<uint> GlamourYes,
        HashSet<uint> GlamourNo);

    /// <summary>Every retainer whose inventory has been seen loaded, keyed by retainer id. Persisted to retainers.json.</summary>
    private readonly Dictionary<string, RetainerRecord> retainers = new();

    /// <summary>Last armoire and glamour dresser snapshot per character, keyed by content id. Persisted to stored.json.</summary>
    private readonly Dictionary<string, StoredState> stored = new();

    /// <summary>The last armoire read logged (#42), so a partial load is logged once, not every write.</summary>
    private string lastArmoireNote = string.Empty;

    private static readonly string[] RecommendSlots =
    [
        "MainHand", "OffHand", "Head", "Body", "Hands", "Waist", "Legs", "Feet", "Ears", "Neck", "Wrists",
        "RingLeft", "RingRight", "SoulCrystal",
    ];

    /// <summary>Class/jobs still to ask the game's recommended gear for, one at a time.</summary>
    private readonly Queue<(uint Id, string Abbreviation)> recommendQueue = new();
    private (uint Id, string Abbreviation)? recommendCurrent;
    private DateTime recommendStartedUtc;
    private bool recommendAnnounce;
    private string? armouryHash;
    private string? armouryHashAtLastRun;
    private DateTime armouryChangedUtc = DateTime.MinValue;
    private DateTime lastArmouryPollUtc = DateTime.MinValue;

    private DateTime lastWriteUtc = DateTime.MinValue;
    private int writeInProgress;

    public Plugin(
        IDalamudPluginInterface pluginInterface,
        IFramework framework,
        IClientState clientState,
        IObjectTable objectTable,
        IPlayerState playerState,
        IGameInventory gameInventory,
        IDataManager dataManager,
        ICommandManager commandManager,
        IChatGui chatGui,
        ICondition condition,
        IGameGui gameGui,
        IUnlockState unlockState,
        IPluginLog log)
    {
        this.pluginInterface = pluginInterface;
        this.framework = framework;
        this.clientState = clientState;
        this.objectTable = objectTable;
        this.playerState = playerState;
        this.gameInventory = gameInventory;
        this.dataManager = dataManager;
        this.commandManager = commandManager;
        this.chatGui = chatGui;
        this.condition = condition;
        this.gameGui = gameGui;
        this.unlockState = unlockState;
        this.log = log;

        this.configDirectory = pluginInterface.GetPluginConfigDirectory();
        Directory.CreateDirectory(this.configDirectory);
        this.pluginDirectory = Path.GetDirectoryName(pluginInterface.AssemblyLocation.FullName) ?? AppContext.BaseDirectory;
        this.pluginVersion = typeof(Plugin).Assembly.GetName().Version?.ToString() ?? string.Empty;
        this.statePath = Path.Combine(this.configDirectory, StateFileName);
        this.retainersPath = Path.Combine(this.configDirectory, RetainersFileName);
        this.storedPath = Path.Combine(this.configDirectory, StoredFileName);
        this.configPath = Path.Combine(this.configDirectory, ConfigFileName);
        this.verdictsPath = Path.Combine(this.configDirectory, VerdictsFileName);
        this.verdictOverlay = new VerdictOverlay(this.verdictsPath, ConfigJsonOptions, this.log);
        this.refreshRunner = new AdvisorRefreshRunner(
            this.pluginDirectory,
            logInfo: msg => this.log.Information("{Message}", msg),
            logWarning: msg => this.log.Warning("{Message}", msg),
            logError: (ex, msg) => this.log.Error(ex, "{Message}", msg));
        this.commandTrigger = new CommandTrigger(Path.Combine(this.configDirectory, "command.txt"), this.TextCommandNames, RunTextCommand);

        try
        {
            var wrapperPath = AdvisorWrapper.WriteWrapper(this.configDirectory, this.pluginDirectory);
            this.log.Information("Wrote advisor CLI wrapper at {Path}", wrapperPath);
        }
        catch (Exception ex)
        {
            this.log.Warning(ex, "Could not write advisor.cmd in {Directory}", this.configDirectory);
        }

        var isFirstInstall = !File.Exists(this.configPath) && !File.Exists(this.statePath);
        this.LoadConfig();
        this.LoadRetainers();
        this.LoadStored();

        this.commandManager.AddHandler(CommandName, new CommandInfo(this.OnCommand)
        {
            HelpMessage = "Save your items. \"/invadvisor help\" lists the commands.",
        });

        this.commandManager.AddHandler(OldCommandName, new CommandInfo(this.OnCommand)
        {
            HelpMessage = $"The same as {CommandName}.",
            ShowInHelp = false,
        });

        this.statusWindow = new StatusWindow(
            this.ReadStatus,
            this.SetHoverVerdicts,
            this.SetLookUpMarketPrices,
            () => this.RequestRefresh(announceInChat: false), this.Answer);
        this.windows.AddWindow(this.statusWindow);

        if (isFirstInstall && !this.config.WelcomeWindowShown)
        {
            this.config.WelcomeWindowShown = true;
            this.SaveConfig();
            this.statusWindow.IsOpen = true;
        }

        this.framework.Update += this.OnFrameworkUpdate;
        this.pluginInterface.UiBuilder.Draw += this.OnDraw;
        this.pluginInterface.UiBuilder.Draw += this.windows.Draw;
        this.pluginInterface.UiBuilder.OpenMainUi += this.OpenStatusWindow;
        this.pluginInterface.UiBuilder.OpenConfigUi += this.OpenStatusWindow;

        this.log.Information(
            "InventoryAdvisor loaded; writing {Path} every {Seconds}s while logged in (automation triggers: {Triggers})",
            this.statePath, WriteIntervalSeconds, this.config.EnableAutomationTriggers ? "enabled (opt-in)" : "disabled (read-only default)");
    }

    public void Dispose()
    {
        this.refreshRunner.Dispose();
        this.pluginInterface.UiBuilder.OpenConfigUi -= this.OpenStatusWindow;
        this.pluginInterface.UiBuilder.OpenMainUi -= this.OpenStatusWindow;
        this.pluginInterface.UiBuilder.Draw -= this.windows.Draw;
        this.pluginInterface.UiBuilder.Draw -= this.OnDraw;
        this.windows.RemoveAllWindows();
        this.framework.Update -= this.OnFrameworkUpdate;
        this.commandManager.RemoveHandler(CommandName);
        this.commandManager.RemoveHandler(OldCommandName);
    }

    private void OpenStatusWindow() => this.statusWindow.IsOpen = true;

    private void CloseStatusWindow() => this.statusWindow.IsOpen = false;

    private PluginStatus ReadStatus()
    {
        var loggedIn = this.clientState.IsLoggedIn && this.objectTable.LocalPlayer != null;
        // The window reports the advice file even while the hover line is off or nobody is logged in.
        var now = DateTime.UtcNow;
        this.verdictOverlay.Poll(now);

        var contentId = loggedIn ? this.playerState.ContentId : 0;
        var saved = this.lastSaved is { } last && last.ContentId == contentId ? last : null;
        var another = this.verdictOverlay.IsForAnotherCharacter(contentId);
        // Drawn every frame; the containers are read twice a second.
        if ((now - this.rows.AtUtc).TotalSeconds >= 0.5)
            this.rows = (now, loggedIn ? this.ReadRows(saved?.Kept, another, now) : []);

        return new PluginStatus(
            loggedIn,
            saved?.AtUtc,
            this.verdictOverlay.State,
            this.verdictOverlay.Entries,
            this.verdictOverlay.Recipes,
            this.rows.Rows,
            LowBagWarning.Threshold(this.RetainerCount()),
            saved?.Kept,
            saved?.GlamourYes,
            saved?.GlamourNo,
            this.verdictOverlay.WrittenAtUtc,
            this.verdictOverlay.AdvisorVersion,
            this.pluginVersion,
            another,
            this.refreshRunner.Snapshot,
            this.config.LookUpMarketPrices,
            this.config.ShowHoverVerdicts,
            this.config.EnableAutomationTriggers);
    }

    private bool retainerRosterErrorLogged;

    /// <summary>This character's retainers in the game's order, or null until it has loaded the list.</summary>
    private List<(string Id, string Name)>? ReadRetainerList(out int listed)
    {
        listed = 0;
        try
        {
            var manager = RetainerManager.Instance();
            if (manager == null || !manager->IsReady)
                return null;

            listed = manager->GetRetainerCount();
            var read = new List<(string, string)>();
            for (uint i = 0; i < listed; i++)
            {
                var retainer = manager->GetRetainerBySortedIndex(i);
                if (retainer != null && retainer->RetainerId != 0)
                    read.Add((retainer->RetainerId.ToString(), retainer->NameString));
            }

            return read;
        }
        catch (Exception ex)
        {
            // Draw asks every frame.
            if (!this.retainerRosterErrorLogged)
            {
                this.retainerRosterErrorLogged = true;
                this.log.Warning(ex, "Could not read the retainer list for the window");
            }

            return null;
        }
    }

    private int RetainerCount() =>
        this.ReadRetainerList(out var listed) is null ? this.retainers.Count : listed;

    private static HeldStack Held(ItemEntry e) => new(e.Container, e.Slot, e.ItemId, e.Hq, e.Quantity);

    private List<HeldStack> ReadContainers(params GameInventoryType[] containers)
    {
        var items = new List<ItemEntry>();
        foreach (var container in containers)
            this.AppendContainer(items, container);
        return items.Select(Held).ToList();
    }

    private Place ReadBags()
    {
        var stacks = this.ReadContainers(
            GameInventoryType.Inventory1, GameInventoryType.Inventory2,
            GameInventoryType.Inventory3, GameInventoryType.Inventory4);
        return new Place("Bags", Places.BagSlots - stacks.Count, stacks);
    }

    private List<KnownRetainer> ReadRetainers(out int? listed)
    {
        var list = this.ReadRetainerList(out var count);
        listed = list is null ? null : count;
        var open = this.retainerSession.IsRetainerOpen ? this.retainerMerger.ConfirmedRetainerId : null;
        KnownRetainer Known(string id, string name)
        {
            if (!this.retainers.TryGetValue(id, out var record))
                return new KnownRetainer(name, null, null);
            // The open retainer is read as it is; the rest as they were when last open.
            var items = id == open && RetainerInventoryLoaded()
                ? this.ReadContainers(RetainerContainers)
                : record.Items.Select(Held).ToList();
            return new KnownRetainer(name, items, ParseUtc(record.SeenAt));
        }

        return list is null
            ? this.retainers.Select(r => Known(r.Key, r.Value.Name)).ToList()
            : list.Select(r => Known(r.Id, r.Name)).ToList();
    }

    private static int SlotCount(GameInventoryType container)
    {
        var manager = InventoryManager.Instance();
        var found = manager == null ? null : manager->GetInventoryContainer((InventoryType)container);
        return found == null || !found->IsLoaded ? 0 : (int)found->Size;
    }

    private IReadOnlyList<PlaceRow> ReadRows(IReadOnlySet<uint>? kept, bool another, DateTime now)
    {
        try
        {
            var places = new List<Place>
            {
                this.ReadBags(),
                Places.Saddlebag(
                    this.saddlebagRead.Observe(windowOpen: false, hasItems: false),
                    this.ReadContainers(
                        GameInventoryType.SaddleBag1, GameInventoryType.SaddleBag2,
                        GameInventoryType.PremiumSaddleBag1, GameInventoryType.PremiumSaddleBag2)),
            };
            var retainersKnown = this.ReadRetainers(out var listed);
            places.AddRange(Places.Retainers(listed, retainersKnown));

            foreach (var (container, name) in ArmouryKinds)
            {
                var size = SlotCount(container);
                var stacks = this.ReadContainers(container);
                if (size > 0 && size - stacks.Count <= Places.ArmouryNearlyFull)
                    places.Add(new Place($"Armoury {name}", size - stacks.Count, stacks));
            }

            this.stored.TryGetValue(this.playerState.ContentId.ToString(), out var storage);
            if (Places.Storage("Armoire", "open it once at an inn",
                    SeenAt(storage?.Armoire is { Complete: true } armoire ? armoire : null), now) is { } armoireRow)
                places.Add(armoireRow);
            if (Places.Storage("Glamour dresser", "open it once", SeenAt(storage?.GlamourDresser), now) is { } dresserRow)
                places.Add(dresserRow);

            var verdicts = this.verdictOverlay.State == AdviceState.Loaded && !another
                ? this.verdictOverlay.Entries
                : null;
            return places.Select(p => Places.Row(p, verdicts, kept)).ToList();
        }
        catch (Exception ex)
        {
            if (!this.rowsErrorLogged)
            {
                this.rowsErrorLogged = true;
                this.log.Warning(ex, "Could not read storage for the window");
            }

            return [];
        }
    }

    private bool rowsErrorLogged;

    private static readonly (GameInventoryType Container, string Name)[] ArmouryKinds =
    [
        (GameInventoryType.ArmoryMainHand, "main hand"), (GameInventoryType.ArmoryOffHand, "off hand"),
        (GameInventoryType.ArmoryHead, "head"), (GameInventoryType.ArmoryBody, "body"),
        (GameInventoryType.ArmoryHands, "hands"), (GameInventoryType.ArmoryLegs, "legs"),
        (GameInventoryType.ArmoryFeets, "feet"), (GameInventoryType.ArmoryEar, "earrings"),
        (GameInventoryType.ArmoryNeck, "necklaces"), (GameInventoryType.ArmoryWrist, "bracelets"),
        (GameInventoryType.ArmoryRings, "rings"), (GameInventoryType.ArmorySoulCrystal, "soul crystals"),
    ];

    /// <summary>The bags as they are now, against the last advice.</summary>
    private PlaceRow ReadBagRow()
    {
        var saved = this.lastSaved is { } last && last.ContentId == this.playerState.ContentId ? last : null;
        var verdicts = this.verdictOverlay.State == AdviceState.Loaded
                       && !this.verdictOverlay.IsForAnotherCharacter(this.playerState.ContentId)
            ? this.verdictOverlay.Entries
            : null;
        return Places.Row(this.ReadBags(), verdicts, saved?.Kept);
    }

    /// <summary>The refresh result, and the line before the bags fill.</summary>
    private void SpeakAboutBags(DateTime now)
    {
        var finished = this.refreshToAnnounce;
        if (finished is null && (now - this.lastBagPollUtc).TotalSeconds < 1)
            return;
        this.lastBagPollUtc = now;
        // A zone change empties the containers for a moment, which is not room.
        if (this.condition[ConditionFlag.BetweenAreas] || SlotCount(GameInventoryType.Inventory1) == 0)
            return;

        this.verdictOverlay.Poll(now, force: finished is not null);
        var row = this.ReadBagRow();
        var free = row.Place.Free ?? Places.BagSlots;
        if (finished is not null)
        {
            this.refreshToAnnounce = null;
            this.chatGui.Print(
                LowBagWarning.Refreshed(finished.HasWarning ? finished.Message : null, free, row.Safe.Count), ChatTag);
        }

        if (this.lowBags.Observe(free, this.RetainerCount(), row.Safe.Count, row.Move.Count) is { } line)
            this.chatGui.Print(line, ChatTag);
    }

    private static DateTime? SeenAt(StoredRecord? record) => ParseUtc(record?.SeenAt);

    private static DateTime? ParseUtc(string? value) =>
        DateTimeOffset.TryParse(value, CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal, out var seen)
            ? seen.UtcDateTime
            : null;

    private void PrintHelp()
    {
        foreach (var line in PluginCommand.HelpLines)
        {
            this.chatGui.Print(line, ChatTag);
        }
    }

    private bool hoverAnchorErrorLogged;

    private void OnDraw()
    {
        if (!this.config.ShowHoverVerdicts)
            return;
        if (!this.clientState.IsLoggedIn || this.objectTable.LocalPlayer == null)
            return;

        var hoveredItem = this.gameGui.HoveredItem;
        if (hoveredItem == 0 || this.verdictOverlay.IsForAnotherCharacter(this.playerState.ContentId))
        {
            this.verdictOverlay.Draw(0);
            return;
        }

        this.verdictOverlay.Draw(hoveredItem, this.ReadHoverAnchor(), Carries);
    }

    private static unsafe bool Carries(uint itemId, bool hq)
    {
        var inventory = InventoryManager.Instance();
        return inventory != null && inventory->GetInventoryItemCount(itemId, hq) > 0;
    }

    private HoverAnchorInput? ReadHoverAnchor()
    {
        try
        {
            var vp = ImGui.GetMainViewport();
            var mouse = ImGui.GetMousePos();
            var stage = AtkStage.Instance();
            if (stage == null)
                return null;

            ScreenRect? tooltipTargetRect = null;
            var tooltipType = (AtkTooltipType)stage->TooltipManager.TooltipType;
            if ((tooltipType & (AtkTooltipType.Item | AtkTooltipType.MiragePrismPrismItem)) != 0)
                tooltipTargetRect = TryGetNodeRect(stage->TooltipManager.TargetNode, vp.Pos);

            var unitManager = stage->RaptureAtkUnitManager;
            var cursorAddon = unitManager != null ? unitManager->AddonCursor : null;
            // CursorAddon.IsVisible stays true during mouse hover; its RootNode visibility tracks whether the UI cursor hand is shown.
            var cursorVisible = cursorAddon != null
                && cursorAddon->IsVisible
                && cursorAddon->RootNode != null
                && cursorAddon->RootNode->IsVisible();

            ScreenRect? focusNodeRect = null;
            ScreenRect? cursorAddonRect = null;
            if (cursorVisible)
            {
                var focusNode = unitManager->CursorFocusNode;
                if (focusNode == null && stage->AtkInputManager != null)
                    focusNode = stage->AtkInputManager->FocusedNode;
                focusNodeRect = TryGetNodeRect(focusNode, vp.Pos);
                cursorAddonRect = TryGetAddonRect(&cursorAddon->AtkUnitBase, vp.Pos);
            }

            return new HoverAnchorInput(mouse, tooltipTargetRect, cursorVisible, focusNodeRect, cursorAddonRect);
        }
        catch (Exception ex)
        {
            if (!this.hoverAnchorErrorLogged)
            {
                this.hoverAnchorErrorLogged = true;
                this.log.Warning(ex, "Could not read selected item bounds; placing hover verdicts at the mouse pointer");
            }
            return null;
        }
    }

    private static ScreenRect? TryGetNodeRect(AtkResNode* node, Vector2 viewportPos)
    {
        if (node == null || !node->IsVisible())
            return null;

        Bounds bounds;
        node->GetBounds(&bounds);
        var rect = new ScreenRect(
            viewportPos.X + bounds.Pos1.X,
            viewportPos.Y + bounds.Pos1.Y,
            viewportPos.X + bounds.Pos2.X,
            viewportPos.Y + bounds.Pos2.Y);
        return rect.IsValid ? rect : null;
    }

    private static ScreenRect? TryGetAddonRect(AtkUnitBase* addon, Vector2 viewportPos)
    {
        if (addon == null || !addon->IsVisible)
            return null;

        var fromRoot = TryGetNodeRect(addon->RootNode, viewportPos);
        if (fromRoot is not null)
            return fromRoot;

        var width = addon->GetScaledWidth(true);
        var height = addon->GetScaledHeight(true);
        if (width <= 0f || height <= 0f)
            return null;

        var rect = new ScreenRect(
            viewportPos.X + addon->X,
            viewportPos.Y + addon->Y,
            viewportPos.X + addon->X + width,
            viewportPos.Y + addon->Y + height);
        return rect.IsValid ? rect : null;
    }

    private void OnFrameworkUpdate(IFramework fw)
    {
        while (this.pendingChatMessages.TryDequeue(out var chat))
        {
            if (chat.IsError)
                this.chatGui.PrintError(chat.Message, ChatTag);
            else
                this.chatGui.Print(chat.Message, ChatTag);
        }

        var now = DateTime.UtcNow;
        var triggersOn = this.config.EnableAutomationTriggers;
        if (triggersOn)
            this.PollLoginTrigger(now);
        else
            this.NoteIgnoredTriggers(now);
        if (this.answersChanged)
        {
            // Write state.json again now, so it and the window's buttons show the answer just saved.
            this.answersChanged = false;
            this.lastWriteUtc = DateTime.MinValue;
        }
        // Only on logout: LocalPlayer is also null during a zone change, which does not unread the saddlebag.
        if (!this.clientState.IsLoggedIn)
        {
            this.saddlebagRead.Reset();
            this.lowBags.Reset();
            this.refreshToAnnounce = null;
            this.retainerSession.Reset();
            this.pendingRetainerCloseFlushDeadlineUtc = null;
            this.retainerMerger.ForgetConfirmed();
            this.transientOpens.ClearRetainer();
            if (this.pendingRefresh is { } dropped)
            {
                this.pendingRefresh = null;
                this.refreshRunner.CompleteWithFailure(
                    RefreshFailureKind.NoData,
                    dropped.Answer == null
                        ? "Logged out. Try again."
                        : "Logged out: answer not saved.",
                    dropped.AnnounceInChat ? r => this.pendingChatMessages.Enqueue((true, r.Message)) : null);
            }
        }
        if (!this.clientState.IsLoggedIn || this.objectTable.LocalPlayer == null)
            return;

        this.ObserveRetainerSession(now);
        if (this.TryFlushDismissedRetainer(now))
            return;

        if (this.pendingRefresh is { } queued && Volatile.Read(ref this.writeInProgress) == 0)
        {
            this.pendingRefresh = null;
            this.lastWriteUtc = now;
            this.WriteStateAndRefresh(queued.LookUpMarketPrices, queued.AnnounceInChat, queued.Answer);
        }

        if (this.config.ShowHoverVerdicts)
            this.verdictOverlay.Poll(now);
        this.SpeakAboutBags(now);

        if (triggersOn)
        {
            this.PollOpenRecipeTrigger(now);
            this.PollAutomationTriggers(now);
            this.CheckPendingInteraction(now);
        }
        this.PollRecommendations(now);

        // A retainer or the saddlebag is only readable while its window is open, which can be
        // shorter than the write interval. Write immediately when a new one appears.
        if ((now - this.lastRetainerPollUtc).TotalSeconds >= 1)
        {
            this.lastRetainerPollUtc = now;
            // Every poll, not only at a write: an empty saddlebag closed again before the next write was still read.
            this.saddlebagRead.Observe(this.SaddlebagWindowOpen(), hasItems: false);
            var key = this.ActiveTransientKey();
            if (this.transientOpens.Observe(key))
            {
                this.lastWriteUtc = now;
                this.retainerStale = false;
                this.retainerMerger.ForgetConfirmed();
                this.WriteState(announce: false);
                if (this.retainerStale)
                {
                    // The game still held the previous retainer's items; try again on the next poll.
                    this.transientOpens.Retry();
                    return;
                }

                this.log.Information("Captured {Key} on open", key);
                return;
            }
        }

        if ((now - this.lastWriteUtc).TotalSeconds < WriteIntervalSeconds)
            return;

        this.lastWriteUtc = now;
        this.WriteState(announce: false);
    }

    private DateTime lastRetainerPollUtc = DateTime.MinValue;
    private readonly TransientOpens transientOpens = new();
    private readonly SaddlebagRead saddlebagRead = new();
    private readonly RetainerBellSession retainerSession = new();
    private readonly RetainerSnapshotMerger retainerMerger = new();
    private DateTime? pendingRetainerCloseFlushDeadlineUtc;

    /// <summary>Set when the open retainer's containers still held another retainer's items.</summary>
    private bool retainerStale;

    /// <summary>Set when a RetainerMarket asking price could not be read during the current retainer read (#14).</summary>
    private bool marketPriceFailed;

    private void ObserveRetainerSession(DateTime now)
    {
        var bell = this.condition[ConditionFlag.OccupiedSummoningBell];
        var listVisible = bell && this.VisibleAddon("RetainerList") != null;
        var transition = this.retainerSession.Observe(bell, listVisible, now);
        if (transition.ClosedRetainer)
        {
            this.transientOpens.ClearRetainer();
            if (this.retainerMerger.ConfirmedRetainerId != null)
                this.pendingRetainerCloseFlushDeadlineUtc = now.AddSeconds(3);
        }
        else if (transition.StartingNewSummon)
        {
            this.pendingRetainerCloseFlushDeadlineUtc = null;
            this.retainerMerger.ForgetConfirmed();
        }
    }

    /// <summary>
    /// Captures items moved in the last seconds before a retainer is dismissed, before the
    /// 30 s timer fires, without re-stamping seenAt when nothing changed.
    /// </summary>
    private unsafe bool TryFlushDismissedRetainer(DateTime now)
    {
        if (this.pendingRetainerCloseFlushDeadlineUtc is not { } deadline)
            return false;

        if (now > deadline || this.retainerSession.IsRetainerOpen || this.retainerMerger.ConfirmedRetainerId == null)
        {
            this.pendingRetainerCloseFlushDeadlineUtc = null;
            if (!this.retainerSession.IsRetainerOpen)
                this.retainerMerger.ForgetConfirmed();
            return false;
        }

        if (Volatile.Read(ref this.writeInProgress) != 0)
            return false;

        try
        {
            var manager = RetainerManager.Instance();
            if (manager == null || !manager->IsReady)
                return false;

            var retainer = manager->GetActiveRetainer();
            var confirmedId = this.retainerMerger.ConfirmedRetainerId;
            if (retainer == null || retainer->RetainerId.ToString() != confirmedId || !RetainerInventoryLoaded())
            {
                this.pendingRetainerCloseFlushDeadlineUtc = null;
                this.retainerMerger.ForgetConfirmed();
                return false;
            }

            var liveItems = new List<ItemEntry>();
            this.marketPriceFailed = false;
            foreach (var container in RetainerContainers)
                this.AppendContainer(liveItems, container);

            this.pendingRetainerCloseFlushDeadlineUtc = null;
            if (this.retainers.TryGetValue(confirmedId, out var saved)
                && string.Equals(saved.Name, retainer->NameString, StringComparison.Ordinal)
                && RetainerSnapshotMerger.SameSnapshot(saved.Items, liveItems))
            {
                this.retainerMerger.ForgetConfirmed();
                return false;
            }

            this.lastWriteUtc = now;
            this.WriteState(announce: false, allowClosingRetainerFlush: true);
            return true;
        }
        catch (Exception ex)
        {
            this.log.Warning(ex, "Could not flush dismissed retainer changes");
            this.pendingRetainerCloseFlushDeadlineUtc = null;
            this.retainerMerger.ForgetConfirmed();
            return false;
        }
    }

    /// <summary>Identifies the retainer or saddlebag currently open, or null when neither is.</summary>
    private unsafe string? ActiveTransientKey()
    {
        try
        {
            if (this.retainerSession.IsRetainerOpen)
            {
                var manager = RetainerManager.Instance();
                var retainer = manager != null && manager->IsReady ? manager->GetActiveRetainer() : null;
                if (retainer != null && retainer->RetainerId != 0 && RetainerInventoryLoaded())
                    return "retainer:" + retainer->RetainerId;
            }

            var inventoryManager = InventoryManager.Instance();
            // The saddlebag's container stays loaded after its window closes (#9), so only its window says it is open.
            var saddle = inventoryManager == null ? null : inventoryManager->GetInventoryContainer(InventoryType.SaddleBag1);
            if (saddle != null && saddle->IsLoaded && this.SaddlebagWindowOpen())
                return "saddlebag";
        }
        catch (Exception ex)
        {
            this.log.Warning(ex, "transient container check failed");
        }

        return null;
    }

    // Test hook: drop a file named open_recipe.txt containing a Recipe row id into the config
    // folder and the plugin opens the game's own Recipe Note to that recipe, then deletes the file.
    // The window that appears is the game's UI, not ours, so its checkmark is independent evidence.
    private DateTime lastTriggerPollUtc = DateTime.MinValue;

    private unsafe void PollOpenRecipeTrigger(DateTime now)
    {
        if ((now - this.lastTriggerPollUtc).TotalSeconds < 1)
            return;
        this.lastTriggerPollUtc = now;

        var triggerPath = Path.Combine(this.configDirectory, "open_recipe.txt");
        if (!File.Exists(triggerPath))
            return;

        try
        {
            var text = File.ReadAllText(triggerPath).Trim();
            File.Delete(triggerPath);
            if (!uint.TryParse(text, out var recipeId))
            {
                this.log.Warning("open_recipe.txt did not contain a recipe id: {Text}", text);
                return;
            }

            var agent = FFXIVClientStructs.FFXIV.Client.UI.Agent.AgentRecipeNote.Instance();
            if (agent == null)
            {
                this.log.Warning("AgentRecipeNote unavailable");
                return;
            }

            agent->OpenRecipeByRecipeId(recipeId);
            this.log.Information("Opened Recipe Note to recipe {Id}", recipeId);
        }
        catch (Exception ex)
        {
            this.log.Error(ex, "open_recipe trigger failed");
        }
    }

    // login.txt (0.8.1.0, #88): a character name, read at character select. The plugin clicks that
    // character in the list and answers Yes to "Log in?", the same events a mouse click and a Yes
    // click send, so it works with the game in the background. Success is logged once logged in.
    private DateTime lastLoginPollUtc = DateTime.MinValue;
    private (string Name, string Step, DateTime NextUtc, DateTime DeadlineUtc)? pendingLogin;

    private AtkUnitBase* VisibleAddon(string name)
    {
        var addon = (AtkUnitBase*)this.gameGui.GetAddonByName(name).Address;
        return addon != null && addon->IsVisible ? addon : null;
    }

    private void PollLoginTrigger(DateTime now)
    {
        if (this.pendingLogin is { } p)
        {
            this.AdvanceLogin(now, p);
            return;
        }
        if ((now - this.lastLoginPollUtc).TotalSeconds < 1)
            return;
        this.lastLoginPollUtc = now;
        var path = Path.Combine(this.configDirectory, "login.txt");
        if (!File.Exists(path))
            return;
        try
        {
            var name = File.ReadAllText(path).Trim();
            File.Delete(path);
            if (this.clientState.IsLoggedIn)
                this.log.Information("login.txt: already logged in, nothing to do");
            else
                this.pendingLogin = (name, "select", now, now.AddSeconds(30));
        }
        catch (Exception ex)
        {
            this.log.Error(ex, "login trigger failed");
        }
    }

    private void AdvanceLogin(DateTime now, (string Name, string Step, DateTime NextUtc, DateTime DeadlineUtc) p)
    {
        if (this.clientState.IsLoggedIn && this.objectTable.LocalPlayer != null)
        {
            this.pendingLogin = null;
            this.log.Information("login.txt: logged in as {Name}", this.objectTable.LocalPlayer.Name.TextValue);
            return;
        }
        if (now > p.DeadlineUtc)
        {
            this.pendingLogin = null;
            this.log.Warning("login.txt: {Name} not logged in; stopped at step '{Step}'", p.Name, p.Step);
            return;
        }
        if (now < p.NextUtc)
            return;
        try
        {
            switch (p.Step)
            {
                case "select":
                {
                    var menu = this.VisibleAddon("_CharaSelectListMenu");
                    if (menu == null)
                        return; // not at character select yet (title screen, loading): keep waiting
                    var entries = AgentLobby.Instance()->LobbyData.CharaSelectEntries;
                    var names = new List<string>();
                    var index = -1;
                    for (var i = 0; i < entries.Count; i++)
                    {
                        var entryName = entries[i].Value->NameString;
                        names.Add(entryName);
                        if (index < 0 && entryName.StartsWith(p.Name, StringComparison.OrdinalIgnoreCase))
                            index = i;
                    }
                    if (index < 0)
                    {
                        this.pendingLogin = null;
                        this.log.Warning("login.txt: no character named {Name} at character select (found: {Names})", p.Name, string.Join(", ", names));
                        return;
                    }
                    var eventIndex = (byte)(5 + index);
                    var evt = new AtkEvent
                    {
                        Listener = (AtkEventListener*)menu,
                        Target = &AtkStage.Instance()->AtkEventTarget,
                        State = new() { StateFlags = (AtkEventStateFlags)eventIndex },
                    };
                    var data = new AtkEventData();
                    menu->ReceiveEvent(AtkEventType.MouseClick, eventIndex, &evt, &data);
                    this.log.Information("login.txt: clicked {Character} (row {Row})", names[index], index);
                    this.pendingLogin = (p.Name, "confirm", now.AddSeconds(1), now.AddSeconds(15));
                    return;
                }
                case "confirm":
                {
                    var yesno = this.VisibleAddon("SelectYesno");
                    if (yesno == null)
                        return;
                    var yes = new AtkValue();
                    yes.SetInt(0);
                    yesno->FireCallback(1, &yes, true);
                    this.log.Information("login.txt: answered Yes to the login prompt");
                    this.pendingLogin = (p.Name, "loading", now, now.AddSeconds(120));
                    return;
                }
            }
        }
        catch (Exception ex)
        {
            this.pendingLogin = null;
            this.log.Error(ex, "login trigger failed at step '{Step}'", p.Step);
        }
    }

    /// <summary>An interaction from interact.txt waiting to be confirmed: the game shows an
    /// Occupied condition (a Summoning Bell sets OccupiedSummoningBell) once it has gone through.</summary>
    private (string Name, ulong ObjectId, float Distance, ulong Result, bool Fallback, DateTime DeadlineUtc)? pendingInteraction;

    private bool IsOccupied() =>
        this.condition[ConditionFlag.OccupiedSummoningBell] || this.condition[ConditionFlag.OccupiedInEvent]
        || this.condition[ConditionFlag.OccupiedInQuestEvent] || this.condition[ConditionFlag.Occupied]
        || this.condition[ConditionFlag.OccupiedInCutSceneEvent];

    // Target the object first, as a click would, then interact without the line-of-sight check: since
    // Dalamud 15.0.3.7 / game 2026.10.06 the old call (no target, line of sight checked) returned
    // without opening the bell (#55). Success is logged only once the game shows it is occupied.
    private void Interact(Dalamud.Game.ClientState.Objects.Types.IGameObject target, string name, float distance, bool fallback)
    {
        var system = FFXIVClientStructs.FFXIV.Client.Game.Control.TargetSystem.Instance();
        var obj = (FFXIVClientStructs.FFXIV.Client.Game.Object.GameObject*)target.Address;
        system->Target = obj;
        ulong result = 0;
        if (fallback)
            system->OpenObjectInteraction(obj);
        else
            result = system->InteractWithObject(obj, false);
        this.pendingInteraction = (name, target.GameObjectId, distance, result, fallback, DateTime.UtcNow.AddSeconds(3));
    }

    private void CheckPendingInteraction(DateTime now)
    {
        if (this.pendingInteraction is not { } p)
            return;
        var how = p.Fallback ? "OpenObjectInteraction" : $"InteractWithObject returned {p.Result}";
        if (this.IsOccupied())
        {
            this.pendingInteraction = null;
            this.log.Information("Interacted with {Name} at {Distance:F1} yalms ({How}); the game shows it open", p.Name, p.Distance, how);
            return;
        }
        if (now < p.DeadlineUtc)
            return;
        this.pendingInteraction = null;
        var target = this.objectTable.FirstOrDefault(o => o != null && o.GameObjectId == p.ObjectId);
        if (!p.Fallback && target != null)
        {
            this.log.Warning("interact.txt: {Name} did not open within 3 s ({How}); trying OpenObjectInteraction", p.Name, how);
            this.Interact(target, p.Name, p.Distance, fallback: true);
            return;
        }
        this.log.Warning("interact.txt: {Name} at {Distance:F1} yalms did not open within 3 s ({How}); the game refused the interaction", p.Name, p.Distance, how);
    }

    // Automation hooks for any script or tool driving the game (2026-09-27). Synthesized keyboard
    // input never reaches a game launched elevated, and a mouse click on a crowded summoning bell hits
    // the players standing on it, so the caller drops a file into the config folder instead; the
    // plugin acts and deletes it.
    //   interact.txt  an object name ("Summoning Bell"): interact with the nearest one, as if clicked
    //   command.txt   one text command starting with "/" ("/saddlebag"): run it as if typed; chat is refused (CommandTrigger)
    private DateTime lastAutomationPollUtc = DateTime.MinValue;

    private unsafe void PollAutomationTriggers(DateTime now)
    {
        if ((now - this.lastAutomationPollUtc).TotalSeconds < 1)
            return;
        this.lastAutomationPollUtc = now;

        var interactPath = Path.Combine(this.configDirectory, "interact.txt");
        if (File.Exists(interactPath))
        {
            try
            {
                var name = File.ReadAllText(interactPath).Trim();
                File.Delete(interactPath);
                var me = this.objectTable.LocalPlayer;
                var target = this.objectTable
                    .Where(o => o != null && o.Name.TextValue == name)
                    .OrderBy(o => System.Numerics.Vector3.Distance(o.Position, me!.Position))
                    .FirstOrDefault();
                if (target == null)
                {
                    this.log.Warning("interact.txt: no object named {Name} nearby", name);
                }
                else
                {
                    var distance = System.Numerics.Vector3.Distance(target.Position, me!.Position);
                    if (!target.IsTargetable)
                        this.log.Warning("interact.txt: {Name} at {Distance:F1} yalms is not targetable right now", name, distance);
                    this.Interact(target, name, distance, fallback: false);
                }
            }
            catch (Exception ex)
            {
                this.log.Error(ex, "interact trigger failed");
            }
        }

        try
        {
            var result = this.commandTrigger.Poll();
            if (result?.Refused is { } reason)
                this.log.Warning("command.txt refused, {Reason}", reason);
            else if (result?.Ran is { } line)
                this.log.Information("Ran text command {Line}", line);
        }
        catch (Exception ex)
        {
            this.log.Error(ex, "command trigger failed");
        }
    }

    /// <summary>The names of each of the game's text commands, in the client's language.</summary>
    private IEnumerable<string[]> TextCommandNames() =>
        this.dataManager.GetExcelSheet<TextCommand>().Select(row => new[]
        {
            row.Command.ExtractText(), row.ShortCommand.ExtractText(), row.Alias.ExtractText(), row.ShortAlias.ExtractText(),
        });

    private static void RunTextCommand(string line)
    {
        var text = FFXIVClientStructs.FFXIV.Client.System.String.Utf8String.FromString(line);
        FFXIVClientStructs.FFXIV.Client.UI.UIModule.Instance()->ProcessChatBoxEntry(text);
        text->Dtor(true);
    }

    private void LoadConfig()
    {
        try
        {
            if (!File.Exists(this.configPath))
            {
                this.config = new PluginConfig();
                return;
            }
            var json = File.ReadAllText(this.configPath);
            this.config = JsonSerializer.Deserialize<PluginConfig>(json, ConfigJsonOptions) ?? new PluginConfig();
        }
        catch (Exception ex)
        {
            this.log.Warning(ex, "Could not load {Path}; defaulting to read-only (automation triggers disabled)", this.configPath);
            this.config = new PluginConfig();
        }
    }

    /// <summary>Writes config.json atomically. False (and an error in the log) when it could not be written.</summary>
    private bool SaveConfig()
    {
        try
        {
            WriteAtomic(this.configPath, JsonSerializer.Serialize(this.config, JsonOptions));
            return true;
        }
        catch (Exception ex)
        {
            this.log.Error(ex, "Could not write {Path}", this.configPath);
            return false;
        }
    }

    private void SetTriggers(bool on)
    {
        var before = this.config.EnableAutomationTriggers;
        this.config.EnableAutomationTriggers = on;
        if (!this.SaveConfig())
        {
            this.config.EnableAutomationTriggers = before;
            this.chatGui.PrintError("Could not write config.json; automation triggers left as they were (see dalamud.log).", ChatTag);
            return;
        }

        this.log.Information("Automation triggers turned {State} with /invadvisor triggers", on ? "on" : "off");
        if (!on)
        {
            // An interaction or login still in progress would otherwise carry on (or retry) when they are turned on again.
            this.pendingInteraction = null;
            this.pendingLogin = null;
            this.chatGui.Print("Automation trigger files are off (read-only): open_recipe.txt, interact.txt, command.txt and login.txt are ignored.", ChatTag);
            return;
        }

        // A file written while triggers were off was not acted on, and whoever wrote it has given up on it.
        // Acting on it now, maybe much later, would surprise them, so it is removed instead.
        var discarded = new List<string>();
        foreach (var name in TriggerFileNames)
        {
            var path = Path.Combine(this.configDirectory, name);
            try
            {
                if (!File.Exists(path))
                    continue;
                File.Delete(path);
                discarded.Add(name);
                this.log.Information("{File} was written while automation triggers were off; removed without acting on it", name);
            }
            catch (Exception ex)
            {
                this.log.Warning(ex, "Could not remove {File}", name);
            }
        }

        this.ignoredTriggerFiles.Clear();
        this.chatGui.Print("Automation trigger files are on: open_recipe.txt, interact.txt, command.txt and login.txt are acted on."
                           + (discarded.Count > 0 ? $" Removed without acting: {string.Join(", ", discarded)}." : string.Empty), ChatTag);
    }

    // While triggers are off the files are left alone (not read, not deleted). Each one that appears is
    // logged once, so whoever wrote it can see in dalamud.log why nothing happened.
    private static readonly string[] TriggerFileNames = ["open_recipe.txt", "interact.txt", "command.txt", "login.txt"];
    private readonly HashSet<string> ignoredTriggerFiles = new();
    private DateTime lastIgnoredPollUtc = DateTime.MinValue;

    private void NoteIgnoredTriggers(DateTime now)
    {
        if ((now - this.lastIgnoredPollUtc).TotalSeconds < 5)
            return;
        this.lastIgnoredPollUtc = now;

        foreach (var name in TriggerFileNames)
        {
            if (!File.Exists(Path.Combine(this.configDirectory, name)))
                this.ignoredTriggerFiles.Remove(name);
            else if (this.ignoredTriggerFiles.Add(name))
                this.log.Warning("{File} ignored: automation triggers are off (\"/invadvisor triggers on\", or \"enableAutomationTriggers\": true in config.json)", name);
        }
    }

    private void SetHoverVerdicts(bool on)
    {
        var before = this.config.ShowHoverVerdicts;
        this.config.ShowHoverVerdicts = on;
        if (!this.SaveConfig())
        {
            this.config.ShowHoverVerdicts = before;
            this.chatGui.PrintError("Not saved; hover advice unchanged. See dalamud.log.", ChatTag);
            return;
        }

        this.log.Information("Hover verdicts turned {State}", on ? "on" : "off");
        this.chatGui.Print(on
            ? "Hover advice is on."
            : "Hover advice is off.", ChatTag);
    }

    private void SetLookUpMarketPrices(bool on)
    {
        var before = this.config.LookUpMarketPrices;
        this.config.LookUpMarketPrices = on;
        if (!this.SaveConfig())
        {
            this.config.LookUpMarketPrices = before;
            this.chatGui.PrintError("Could not write config.json; market price setting left as it was (see dalamud.log).", ChatTag);
            return;
        }

        this.log.Information("Look up market prices turned {State}", on ? "on" : "off");
    }

    private void Answer(VerdictEntry entry, AdviceChoice choice)
    {
        if (!this.clientState.IsLoggedIn || this.objectTable.LocalPlayer == null ||
            this.verdictOverlay.IsForAnotherCharacter(this.playerState.ContentId) ||
            !this.dataManager.GetExcelSheet<Item>().TryGetRow(entry.ItemId, out var item) ||
            !this.refreshRunner.TryBegin())
            return;

        var answer = new ItemAnswer(entry.ItemId, item.EquipSlotCategory.RowId != 0, choice);
        this.StartReservedRefresh(this.config.LookUpMarketPrices, announceInChat: false, answer);
    }

    private void RequestRefresh(bool announceInChat)
    {
        if (!this.clientState.IsLoggedIn || this.objectTable.LocalPlayer == null)
        {
            if (announceInChat)
                this.chatGui.PrintError("Log in first.", ChatTag);
            return;
        }

        if (this.refreshRunner.TryBegin())
            this.StartReservedRefresh(this.config.LookUpMarketPrices, announceInChat, answer: null);
    }

    private void StartReservedRefresh(bool lookUpMarketPrices, bool announceInChat, ItemAnswer? answer)
    {
        if (Volatile.Read(ref this.writeInProgress) != 0)
        {
            this.pendingRefresh = (lookUpMarketPrices, announceInChat, answer);
            return;
        }

        this.lastWriteUtc = DateTime.UtcNow;
        this.WriteStateAndRefresh(lookUpMarketPrices, announceInChat, answer);
    }

    private void WriteStateAndRefresh(bool lookUpMarketPrices, bool announceInChat, ItemAnswer? answer)
    {
        void OnFinished(RefreshSnapshot result)
        {
            if (answer != null)
                this.answersChanged = true;
            if (!announceInChat)
                return;
            if (result.Phase == RefreshPhase.Failed)
                this.pendingChatMessages.Enqueue((true, result.Message));
            else
                this.refreshToAnnounce = result;   // the counts are read on the framework thread
        }

        this.WriteState(announce: false, onCompleted: saved =>
        {
            if (!saved)
            {
                this.refreshRunner.CompleteWithFailure(
                    RefreshFailureKind.NoData,
                    answer == null
                        ? "Could not save your items. See dalamud.log."
                        : "Answer not saved. See dalamud.log.",
                    OnFinished);
                return;
            }

            _ = this.refreshRunner.RunAfterBeginAsync(this.statePath, this.verdictsPath, lookUpMarketPrices, OnFinished, answer);
        });
    }

    private void OnCommand(string command, string arguments)
    {
        var action = PluginCommand.Parse(arguments);
        if (!PluginCommand.WorksWhileLoggedOut(action) && (!this.clientState.IsLoggedIn || this.objectTable.LocalPlayer == null))
        {
            this.chatGui.PrintError("Log in first.", ChatTag);
            return;
        }

        switch (action)
        {
            case PluginCommandAction.Help:
                this.PrintHelp();
                return;
            case PluginCommandAction.OpenWindow:
                this.OpenStatusWindow();
                this.log.Information("Status window opened via {Command}", command);
                return;
            case PluginCommandAction.CloseWindow:
                this.CloseStatusWindow();
                this.log.Information("Status window closed via {Command}", command);
                return;
            case PluginCommandAction.VerdictsOn:
                this.SetHoverVerdicts(true);
                return;
            case PluginCommandAction.VerdictsOff:
                this.SetHoverVerdicts(false);
                return;
            case PluginCommandAction.VerdictsStatus:
            {
                var status = this.config.ShowHoverVerdicts ? "on (default)" : "off";
                this.chatGui.Print($"Hover advice is {status}. \"/invadvisor verdicts on|off\" changes it.", ChatTag);
                return;
            }
            case PluginCommandAction.TriggersOn:
                this.SetTriggers(true);
                return;
            case PluginCommandAction.TriggersOff:
                this.SetTriggers(false);
                return;
            case PluginCommandAction.TriggersStatus:
            {
                var status = this.config.EnableAutomationTriggers ? "on (opt-in)" : "off (read-only, the default)";
                this.chatGui.Print($"Automation trigger files are {status}. Use \"/invadvisor triggers on\" or \"/invadvisor triggers off\".", ChatTag);
                return;
            }
            case PluginCommandAction.Refresh:
                this.RequestRefresh(announceInChat: true);
                return;
            case PluginCommandAction.Recommend:
            {
                var count = this.QueueRecommendations(announce: true);
                this.chatGui.Print(count > 0
                    ? "Checking Recommended Gear."
                    : "Already checking Recommended Gear.", ChatTag);
                return;
            }
            case PluginCommandAction.WriteState:
            default:
                this.lastWriteUtc = DateTime.UtcNow;
                this.WriteState(announce: true);
                return;
        }
    }

    /// <summary>
    /// Queue every class/job with a level for the game's own Equip Recommended Gear (#36 follow-up: Daniel wants
    /// "best" to be whatever the game's optimizer says). Returns how many were queued; 0 when a run is in progress.
    /// </summary>
    private int QueueRecommendations(bool announce)
    {
        if (this.recommendQueue.Count > 0 || this.recommendCurrent != null)
            return 0;

        var ps = PlayerState.Instance();
        if (ps == null)
            return 0;

        var levels = ps->ClassJobLevels;
        foreach (var row in this.dataManager.GetExcelSheet<ClassJob>())
        {
            var index = row.ExpArrayIndex;
            var abbreviation = row.Abbreviation.ExtractText();
            if (row.RowId == 0 || index < 0 || index >= levels.Length || levels[index] <= 0 || string.IsNullOrWhiteSpace(abbreviation))
                continue;
            this.recommendQueue.Enqueue((row.RowId, abbreviation));
        }

        this.recommendAnnounce = announce;
        this.armouryHashAtLastRun = this.armouryHash;
        this.log.Information("Queued Recommended Gear for {Count} classes and jobs", this.recommendQueue.Count);
        return this.recommendQueue.Count;
    }

    /// <summary>
    /// Drives the queue one class/job at a time: SetupForClassJob, wait until the module stops updating (it works
    /// one slot per frame), read its 14 picks. Read-only: EquipRecommendedGear is never called. Also re-runs by
    /// itself once the armoury chest and equipped gear have been unchanged for 10 seconds after a change.
    /// </summary>
    private void PollRecommendations(DateTime now)
    {
        try
        {
            var module = RecommendEquipModule.Instance();
            if (module == null)
                return;

            if (this.recommendCurrent is { } current)
            {
                if (module->IsUpdating && (now - this.recommendStartedUtc).TotalSeconds < 5)
                    return;

                var record = new RecommendationRecord { ComputedAt = now.ToString("o"), Level = module->Level };
                var items = module->RecommendedItems;
                for (var i = 0; i < items.Length && i < RecommendSlots.Length; i++)
                {
                    var item = items[i].Value;
                    if (item == null || item->ItemId == 0)
                        continue;
                    var id = item->ItemId;
                    var hq = item->Flags.HasFlag(InventoryItem.ItemFlags.HighQuality);
                    if (id >= 1_000_000)
                    {
                        id -= 1_000_000;
                        hq = true;
                    }
                    else if (id >= 500_000)
                    {
                        id -= 500_000;
                    }

                    record.Items.Add(new RecommendedItem
                    {
                        Slot = RecommendSlots[i],
                        ItemId = id,
                        Hq = hq,
                        Container = item->Container.ToString(),
                        ContainerSlot = item->Slot,
                    });
                }

                this.pendingRecommendations[current.Abbreviation] = record;
                this.recommendCurrent = null;
                if (this.recommendQueue.Count == 0)
                {
                    // Leave the module set up for the class/job being played, as the game would have it.
                    var ps = PlayerState.Instance();
                    if (ps != null)
                        module->SetupForClassJob(ps->CurrentClassJobId);
                    this.log.Information("Recommended Gear collected for {Count} classes and jobs", this.pendingRecommendations.Count);
                    this.lastWriteUtc = now;
                    this.WriteState(announce: this.recommendAnnounce);
                }

                return;
            }

            if (this.recommendQueue.Count > 0)
            {
                if (module->IsUpdating)
                    return; // the game (or the player) is using it right now
                var next = this.recommendQueue.Dequeue();
                module->SetupForClassJob((byte)next.Id);
                this.recommendCurrent = next;
                this.recommendStartedUtc = now;
                return;
            }

            if ((now - this.lastArmouryPollUtc).TotalSeconds < 5)
                return;
            this.lastArmouryPollUtc = now;
            var hash = this.ArmouryHash();
            if (hash != this.armouryHash)
            {
                this.armouryHash = hash;
                this.armouryChangedUtc = now;
            }
            else if (hash != this.armouryHashAtLastRun && (now - this.armouryChangedUtc).TotalSeconds >= 10)
            {
                this.QueueRecommendations(announce: false);
            }
        }
        catch (Exception ex)
        {
            this.log.Warning(ex, "Recommended Gear collection failed; dropping this run");
            this.recommendQueue.Clear();
            this.recommendCurrent = null;
        }
    }

    /// <summary>Picks collected in the current run, merged into stored.json on the next write.</summary>
    private readonly Dictionary<string, RecommendationRecord> pendingRecommendations = new();

    private string ArmouryHash()
    {
        var entries = new List<ItemEntry>();
        foreach (var container in PlayerContainers)
        {
            var name = container.ToString();
            if (name.StartsWith("Armory") || name == "EquippedItems")
                this.AppendContainer(entries, container);
        }

        return string.Join(";", entries.Select(e => $"{e.Container}/{e.Slot}/{e.ItemId}/{e.Hq}"));
    }

    /// <summary>Builds the snapshot on the framework thread, then serializes and writes it off-thread.</summary>
    private void WriteState(bool announce, Action<bool>? onCompleted = null, bool allowClosingRetainerFlush = false)
    {
        if (Interlocked.CompareExchange(ref this.writeInProgress, 1, 0) != 0)
        {
            this.log.Debug("Skipping write, previous write still in progress");
            onCompleted?.Invoke(false);
            return;
        }

        StateFile state;
        try
        {
            state = this.BuildSnapshot();
        }
        catch (Exception ex)
        {
            Volatile.Write(ref this.writeInProgress, 0);
            this.log.Error(ex, "Failed to build state snapshot");
            if (announce)
                this.chatGui.PrintError($"Snapshot failed: {ex.Message}", ChatTag);
            onCompleted?.Invoke(false);
            return;
        }

        var retainersChanged = this.MergeActiveRetainer(state, allowClosingRetainerFlush);
        var storedChanged = this.MergeStorage(state);
        state.UnlockItems = this.Collect(state, "unlockItems", () => this.ReadUnlockItems(state));
        var storedCopy = storedChanged ? new Dictionary<string, StoredState>(this.stored) : null;
        var captured = DateTime.UtcNow;
        var summary = $"{state.Inventory.Count} items, {state.CompletedRecipes.Count} recipes, " +
                      $"{state.GatheredItems.Count} gathered, {state.CaughtFish.Count} fish, " +
                      $"{state.UnlockedMounts.Count} mounts, {state.UnlockedMinions.Count} minions, " +
                      $"{state.UnlockedOrchestrion.Count} orchestrion, {state.UnlockedSecretRecipeBooks.Count} master books, " +
                      $"{state.JobLevels.Count} job levels, {state.Gearsets.Count} gearsets, {state.Retainers.Count} retainers, " +
                      $"armoire {ArmoireSummary(state.Armoire)}, " +
                      $"dresser {(state.GlamourDresser == null ? "not seen" : state.GlamourDresser.Items.Count.ToString())}";

        Task.Run(() =>
        {
            var wroteState = false;
            try
            {
                state.ReadAnswers(JsonOptions, (ex, name) => this.log.Warning(ex, "Could not include {Name} in the item snapshot", name));
                WriteAtomic(this.statePath, JsonSerializer.Serialize(state, JsonOptions));
                this.lastSaved = new SavedSnapshot(
                    captured,
                    state.Inventory.Count,
                    state.Character.ContentId,
                    [.. state.Keep],
                    [.. state.Glamour.Yes],
                    [.. state.Glamour.No]);
                wroteState = true;
                if (retainersChanged)
                    WriteAtomic(this.retainersPath, JsonSerializer.Serialize(state.Retainers, JsonOptions));
                if (storedCopy != null)
                    WriteAtomic(this.storedPath, JsonSerializer.Serialize(storedCopy, JsonOptions));

                this.log.Information("Wrote {Path}: {Summary}", this.statePath, summary);
                if (announce)
                    this.chatGui.Print("Items saved.", ChatTag);
            }
            catch (Exception ex)
            {
                this.log.Error(ex, "Failed to write {Path}", this.statePath);
                if (announce)
                    this.chatGui.PrintError($"Write failed: {ex.Message}", ChatTag);
            }
            finally
            {
                Volatile.Write(ref this.writeInProgress, 0);
                onCompleted?.Invoke(wroteState);
            }
        });
    }

    private StateFile BuildSnapshot()
    {
        var state = new StateFile
        {
            WrittenAt = DateTime.UtcNow.ToString("o"),
            GameVersion = this.GetGameVersion(),
            DalamudVersion = this.pluginInterface.GetDalamudVersion().Version?.ToString() ?? string.Empty,
            Character = new CharacterInfo
            {
                Name = this.playerState.CharacterName,
                World = this.playerState.HomeWorld.ValueNullable?.Name.ExtractText() ?? string.Empty,
                CurrentWorld = this.playerState.CurrentWorld.ValueNullable?.Name.ExtractText() ?? string.Empty,
                ContentId = this.playerState.ContentId,
            },
        };

        // Current class and its level come from Dalamud's IPlayerState (no ClientStructs involved).
        try
        {
            state.Character.Level = this.playerState.Level;
            state.Character.ClassJob = this.playerState.ClassJob.ValueNullable?.Abbreviation.ExtractText() ?? string.Empty;
        }
        catch (Exception ex)
        {
            this.log.Warning(ex, "Could not read current class/level");
            state.Errors.Add("characterLevel");
        }

        // Must-haves: inventory and completed recipes. Let these throw so the caller logs a failed snapshot.
        foreach (var container in PlayerContainers)
            this.AppendContainer(state.Inventory, container);

        state.SaddlebagLoaded = this.saddlebagRead.Observe(this.SaddlebagWindowOpen(), state.Inventory.Any(IsInSaddlebag));

        foreach (var recipe in this.dataManager.GetExcelSheet<Recipe>())
        {
            if (recipe.RowId != 0 && QuestManager.IsRecipeComplete(recipe.RowId))
                state.CompletedRecipes.Add(recipe.RowId);
        }

        // Nice-to-haves: each one is isolated so a bad signature or bit-array bounds problem only empties that list.
        state.GatheredItems = this.Collect(state, "gatheredItems", () =>
        {
            var list = new List<uint>();
            foreach (var row in this.dataManager.GetExcelSheet<GatheringItem>())
            {
                if (row.RowId != 0 && row.RowId <= ushort.MaxValue && QuestManager.IsGatheringItemGathered((ushort)row.RowId))
                    list.Add(row.RowId);
            }

            return list;
        });

        state.CaughtFish = this.Collect(state, "caughtFish", () =>
        {
            var ps = PlayerState.Instance();
            if (ps == null)
                throw new InvalidOperationException("PlayerState.Instance() is null");

            var list = new List<uint>();
            foreach (var row in this.dataManager.GetExcelSheet<FishParameter>())
            {
                // ClientStructs: only valid for rows where IsInLog is true (bit array is sized to the last such row).
                if (row.RowId != 0 && row.IsInLog && ps->IsFishCaught(row.RowId))
                    list.Add(row.RowId);
            }

            return list;
        });

        state.UnlockedMounts = this.Collect(state, "unlockedMounts", () =>
        {
            var ps = PlayerState.Instance();
            if (ps == null)
                throw new InvalidOperationException("PlayerState.Instance() is null");

            var list = new List<uint>();
            foreach (var row in this.dataManager.GetExcelSheet<Mount>())
            {
                if (row.RowId != 0 && ps->IsMountUnlocked(row.RowId))
                    list.Add(row.RowId);
            }

            return list;
        });

        state.UnlockedMinions = this.Collect(state, "unlockedMinions", () =>
        {
            var ui = UIState.Instance();
            if (ui == null)
                throw new InvalidOperationException("UIState.Instance() is null");

            var list = new List<uint>();
            foreach (var row in this.dataManager.GetExcelSheet<Companion>())
            {
                if (row.RowId != 0 && ui->IsCompanionUnlocked(row.RowId))
                    list.Add(row.RowId);
            }

            return list;
        });

        state.UnlockedSecretRecipeBooks = this.Collect(state, "unlockedSecretRecipeBooks", () =>
        {
            var ps = PlayerState.Instance();
            if (ps == null)
                throw new InvalidOperationException("PlayerState.Instance() is null");

            var list = new List<uint>();
            foreach (var row in this.dataManager.GetExcelSheet<SecretRecipeBook>())
            {
                if (row.RowId != 0 && ps->IsSecretRecipeBookUnlocked(row.RowId))
                    list.Add(row.RowId);
            }

            return list;
        });

        state.UnlockedOrchestrion = this.Collect(state, "unlockedOrchestrion", () =>
        {
            var ps = PlayerState.Instance();
            if (ps == null)
                throw new InvalidOperationException("PlayerState.Instance() is null");

            var list = new List<uint>();
            foreach (var row in this.dataManager.GetExcelSheet<Orchestrion>())
            {
                if (row.RowId != 0 && ps->IsOrchestrionRollUnlocked(row.RowId))
                    list.Add(row.RowId);
            }

            return list;
        });

        // Job levels: PlayerState.ClassJobLevels is indexed by ClassJob.ExpArrayIndex, not by row id.
        // A job and its base class share one index (GLA/PLD, CNJ/WHM, ...), so both abbreviations appear.
        var jobLevelsById = new Dictionary<uint, int>();
        state.JobLevels = this.Collect(state, "jobLevels", () =>
        {
            var ps = PlayerState.Instance();
            if (ps == null)
                throw new InvalidOperationException("PlayerState.Instance() is null");

            var levels = ps->ClassJobLevels;
            var byAbbreviation = new Dictionary<string, int>();
            foreach (var row in this.dataManager.GetExcelSheet<ClassJob>())
            {
                var index = row.ExpArrayIndex;
                if (row.RowId == 0 || index < 0 || index >= levels.Length)
                    continue;

                int level = levels[index];
                if (level <= 0)
                    continue;

                var abbreviation = row.Abbreviation.ExtractText();
                if (string.IsNullOrWhiteSpace(abbreviation))
                    continue; // placeholder rows (no abbreviation) share an exp index with a real class

                byAbbreviation[abbreviation] = level;
                jobLevelsById[row.RowId] = level;
            }

            return byAbbreviation;
        });
        state.JobLevelsById = jobLevelsById;

        state.Gearsets = this.Collect(state, "gearsets", () => this.ReadGearsets());

        state.Progress = this.Collect(state, "progress", () =>
        {
            var ps = PlayerState.Instance();
            if (ps == null)
                throw new InvalidOperationException("PlayerState.Instance() is null");

            return new ProgressInfo
            {
                GrandCompany = ps->GrandCompany,
                GrandCompanyRank = ps->GetGrandCompanyRank(),
                DesynthesisUnlocked = QuestManager.IsQuestComplete(DesynthesisQuest),
            };
        });

        return state;
    }

    /// <summary>
    /// Every gearset the module reports as valid and existing. Item ids are base ids: the module stores
    /// HQ items as id + 1,000,000, which is stripped here and reported as <c>hq</c> instead.
    /// </summary>
    private List<GearsetRecord> ReadGearsets()
    {
        const uint HqOffset = 1_000_000;

        var module = RaptureGearsetModule.Instance();
        if (module == null)
            throw new InvalidOperationException("RaptureGearsetModule.Instance() is null");

        var abbreviations = new Dictionary<uint, string>();
        foreach (var row in this.dataManager.GetExcelSheet<ClassJob>())
            abbreviations[row.RowId] = row.Abbreviation.ExtractText();

        var list = new List<GearsetRecord>();
        var entries = module->Entries;
        for (var i = 0; i < entries.Length; i++)
        {
            if (!module->IsValidGearset(i))
                continue;

            ref var entry = ref entries[i];
            if (!entry.Flags.HasFlag(RaptureGearsetModule.GearsetFlag.Exists))
                continue;

            var record = new GearsetRecord
            {
                Id = entry.Id,
                Name = entry.NameString,
                ClassJob = abbreviations.TryGetValue(entry.ClassJob, out var abbreviation) ? abbreviation : string.Empty,
            };

            var items = entry.Items;
            for (var slot = 0; slot < items.Length; slot++)
            {
                var itemId = items[slot].ItemId;
                if (itemId == 0)
                    continue;

                var hq = itemId >= HqOffset;
                record.Items.Add(new GearsetItemRecord
                {
                    Slot = ((RaptureGearsetModule.GearsetItemIndex)slot).ToString(),
                    ItemId = hq ? itemId - HqOffset : itemId,
                    Hq = hq,
                });
            }

            list.Add(record);
        }

        return list;
    }

    /// <summary>
    /// Whether this character has learned each item that teaches something when used (minion, mount, card, orchestrion
    /// roll, emote, hairstyle, barding, ...), asked through Dalamud's IUnlockState, which wraps the game's own checks
    /// (#12). Covers every held item (bags, armoury, saddlebag, every retainer seen) and every item a recipe makes from a
    /// held item, so a Faded Copy can be judged by the orchestrion roll it becomes.
    /// </summary>
    private Dictionary<uint, bool> ReadUnlockItems(StateFile state)
    {
        var sheet = this.dataManager.GetExcelSheet<Item>();
        var held = new HashSet<uint>(state.Inventory.Select(e => e.ItemId));
        foreach (var record in state.Retainers.Values)
            held.UnionWith(record.Items.Select(e => e.ItemId));
        var products = this.ProductsByIngredient();
        var ids = new HashSet<uint>(held);
        foreach (var id in held)
        {
            if (products.TryGetValue(id, out var made))
                ids.UnionWith(made);
        }

        var result = new Dictionary<uint, bool>();
        foreach (var id in ids)
        {
            if (id == 0 || !sheet.TryGetRow(id, out var row) || !this.unlockState.IsItemUnlockable(row))
                continue;
            result[id] = this.unlockState.IsItemUnlocked(row);
        }

        return result;
    }

    private Dictionary<uint, HashSet<uint>>? productsByIngredient;

    /// <summary>Ingredient item id to the items recipes make from it, built once from the Recipe sheet.</summary>
    private Dictionary<uint, HashSet<uint>> ProductsByIngredient()
    {
        if (this.productsByIngredient != null)
            return this.productsByIngredient;
        var map = new Dictionary<uint, HashSet<uint>>();
        foreach (var recipe in this.dataManager.GetExcelSheet<Recipe>())
        {
            var result = recipe.ItemResult.RowId;
            if (result == 0)
                continue;
            foreach (var ingredient in recipe.Ingredient)
            {
                var id = ingredient.RowId;
                if (id == 0)
                    continue;
                if (!map.TryGetValue(id, out var set))
                    map[id] = set = new HashSet<uint>();
                set.Add(result);
            }
        }

        return this.productsByIngredient = map;
    }

    private T Collect<T>(StateFile state, string name, Func<T> producer)
        where T : new()
    {
        try
        {
            return producer();
        }
        catch (Exception ex)
        {
            this.log.Warning(ex, "Could not collect {Section}; emitting an empty section", name);
            state.Errors.Add(name);
            return new T();
        }
    }

    private string? GetGameVersion()
    {
        try
        {
            return this.dataManager.GameData.Repositories.TryGetValue("ffxiv", out var repo) ? repo.Version : null;
        }
        catch (Exception ex)
        {
            this.log.Warning(ex, "Could not read game version");
            return null;
        }
    }

    private void AppendContainer(List<ItemEntry> target, GameInventoryType container)
    {
        var items = this.gameInventory.GetInventoryItems(container);
        for (var i = 0; i < items.Length; i++)
        {
            ref readonly var item = ref items[i];
            if (item.IsEmpty || item.ItemId == 0)
                continue;

            var entry = new ItemEntry
            {
                Container = container.ToString(),
                Slot = (int)item.InventorySlot,
                ItemId = item.BaseItemId,
                Quantity = item.Quantity,
                Hq = item.IsHq,
                Collectable = item.IsCollectable,
                Spiritbond = item.SpiritbondOrCollectability,
                Condition = item.Condition,
                GlamourId = item.GlamourId,
            };

            var stains = item.Stains;
            for (var s = 0; s < stains.Length; s++)
                entry.Stains.Add(stains[s]);

            var materia = item.Materia;
            var grades = item.MateriaGrade;
            for (var m = 0; m < materia.Length; m++)
            {
                if (materia[m] == 0)
                    continue;

                entry.Materia.Add(new MateriaEntry
                {
                    Id = materia[m],
                    Grade = m < grades.Length ? grades[m] : 0,
                });
            }

            if (container == GameInventoryType.RetainerMarket)
            {
                try
                {
                    var invMgr = InventoryManager.Instance();
                    if (invMgr != null)
                    {
                        var price = invMgr->GetRetainerMarketPrice((short)item.InventorySlot);
                        if (price > 0)
                            entry.Price = price;
                    }
                }
                catch (Exception ex)
                {
                    this.log.Debug(ex, "Could not read RetainerMarket price for slot {Slot}", item.InventorySlot);
                    this.marketPriceFailed = true;
                }
            }

            target.Add(entry);
        }
    }

    /// <summary>
    /// If a retainer is currently open at the summoning bell (or closing right after items moved),
    /// snapshot her containers into the in-memory dictionary. Always copies the accumulated dictionary
    /// onto <paramref name="state"/>. Returns true when the dictionary changed.
    /// </summary>
    private bool MergeActiveRetainer(StateFile state, bool allowClosingRetainerFlush = false)
    {
        var changed = false;
        try
        {
            var now = DateTime.UtcNow;
            this.ObserveRetainerSession(now);
            var canRead = this.retainerSession.IsRetainerOpen || allowClosingRetainerFlush;
            var manager = canRead ? RetainerManager.Instance() : null;
            var retainer = manager != null && manager->IsReady ? manager->GetActiveRetainer() : null;
            if (canRead && retainer != null && retainer->RetainerId != 0 && RetainerInventoryLoaded())
            {
                var items = new List<ItemEntry>();
                this.marketPriceFailed = false;
                foreach (var container in RetainerContainers)
                    this.AppendContainer(items, container);
                if (this.marketPriceFailed)
                    state.Errors.Add("retainerMarketPrice");

                var candidate = new RetainerReadCandidate(
                    retainer->RetainerId.ToString(),
                    retainer->NameString,
                    retainer->ItemCount,
                    items);
                var result = this.retainerMerger.Merge(
                    this.retainers,
                    candidate,
                    state.Inventory,
                    now,
                    closingFlush: allowClosingRetainerFlush && !this.retainerSession.IsRetainerOpen);
                if (result.Stale)
                    this.retainerStale = true;
                if (result.Changed)
                    changed = true;
                if (result.LogMessage != null)
                {
                    switch (result.LogLevel)
                    {
                        case RetainerMergeLogLevel.Debug:
                            this.log.Debug("{Message}", result.LogMessage);
                            break;
                        case RetainerMergeLogLevel.Information:
                            this.log.Information("{Message}", result.LogMessage);
                            break;
                        case RetainerMergeLogLevel.Warning:
                            this.log.Warning("{Message}", result.LogMessage);
                            break;
                    }
                }
            }
            else if (allowClosingRetainerFlush && !this.retainerSession.IsRetainerOpen)
            {
                this.retainerMerger.ForgetConfirmed();
            }
        }
        catch (Exception ex)
        {
            this.log.Warning(ex, "Could not read active retainer; keeping previously seen retainers");
            state.Errors.Add("retainers");
        }

        if (this.RefreshRetainerMetadata(state))
            changed = true;

        state.Retainers = new Dictionary<string, RetainerRecord>(this.retainers);
        return changed;
    }

    /// <summary>
    /// Refreshes per-retainer metadata (class/job, level, venture id and completion time, market count, gil)
    /// from RetainerManager for every retainer once the retainer list is ready (0.10.0.0, #14).
    /// </summary>
    private bool RefreshRetainerMetadata(StateFile state)
    {
        var changed = false;
        try
        {
            var manager = RetainerManager.Instance();
            if (manager == null || !manager->IsReady)
                return false;

            var classJobSheet = this.dataManager.GetExcelSheet<ClassJob>();
            var count = manager->GetRetainerCount();
            for (uint i = 0; i < count; i++)
            {
                var r = manager->GetRetainerBySortedIndex(i);
                if (r == null || r->RetainerId == 0)
                    continue;

                // Only retainers whose items have been seen: a record with no items would read as an empty retainer
                // with all its slots free to the advisor's plan. A retainer gets her metadata from her first opening on.
                var id = r->RetainerId.ToString();
                if (!this.retainers.TryGetValue(id, out var rec))
                    continue;

                var name = r->NameString;
                var abbr = classJobSheet?.GetRowOrDefault(r->ClassJob)?.Abbreviation.ExtractText();
                var classJob = string.IsNullOrEmpty(abbr) ? null : abbr;
                int level = r->Level;
                uint ventureId = r->VentureId;
                var ventureComplete = r->VentureComplete > 0
                    ? DateTimeOffset.FromUnixTimeSeconds(r->VentureComplete).UtcDateTime.ToString("o")
                    : null;
                int marketCount = r->MarketItemCount;
                ulong gil = r->Gil;

                if (rec.Name != name || rec.ClassJob != classJob || rec.Level != level
                    || rec.VentureId != ventureId || rec.VentureComplete != ventureComplete
                    || rec.MarketItemCount != marketCount || rec.Gil != gil)
                {
                    rec.Name = name;
                    rec.ClassJob = classJob;
                    rec.Level = level;
                    rec.VentureId = ventureId;
                    rec.VentureComplete = ventureComplete;
                    rec.MarketItemCount = marketCount;
                    rec.Gil = gil;
                    changed = true;
                }
            }
        }
        catch (Exception ex)
        {
            this.log.Warning(ex, "Could not read retainer metadata from RetainerManager");
            state.Errors.Add("retainerMetadata");
        }

        return changed;
    }

    /// <summary>
    /// If the armoire or the glamour dresser is loaded right now, snapshot it for the current character (#36).
    /// Always copies this character's last snapshots onto <paramref name="state"/>. Returns true when a snapshot was taken.
    /// </summary>
    private bool MergeStorage(StateFile state)
    {
        if (state.Character.ContentId == 0)
            return false;

        var key = state.Character.ContentId.ToString();
        if (!this.stored.TryGetValue(key, out var entry))
        {
            entry = new StoredState();
            this.stored[key] = entry;
        }

        var changed = false;
        var now = DateTime.UtcNow.ToString("o");
        try
        {
            var ui = UIState.Instance();
            if (ui != null && ui->Cabinet.IsCabinetLoaded())
            {
                // #42: after login the game can hold only the first part of the armoire (on 2026-10-29
                // and 10-30 every item up to Cabinet row 972 and none after) and still report it loaded.
                // Only a list whose bits reach the last Cabinet row that holds an item is the whole
                // armoire; a shorter one never replaces the last complete snapshot.
                var sheet = this.dataManager.GetExcelSheet<Lumina.Excel.Sheets.Cabinet>();
                var rows = sheet.Where(r => r.Item.RowId != 0).Max(r => r.RowId) + 1;
                var covered = ui->Cabinet.UnlockedItems.LongCount * 8;
                var record = new StoredRecord { SeenAt = now, Complete = true };
                foreach (var row in sheet)
                {
                    if (row.RowId != 0 && row.Item.RowId != 0 && ui->Cabinet.IsItemInCabinet(row.RowId))
                        record.Items.Add(new StoredItem { ItemId = row.Item.RowId });
                }

                var partial = covered < rows;
                var note = $"{record.Items.Count} items; list covers {covered} rows, needs {rows}";
                if (note != this.lastArmoireNote)
                {
                    this.lastArmoireNote = note;
                    if (partial)
                        this.log.Information("Armoire partly loaded ({Note}); keeping the last complete list ({Kept})",
                                             note, entry.Armoire is { Complete: true } ? $"{entry.Armoire.Items.Count}, seen {entry.Armoire.SeenAt}" : "none");
                    else
                        this.log.Information("Armoire loaded ({Note})", note);
                }

                if (!partial)
                {
                    entry.Armoire = record;
                    changed = true;
                }
            }
        }
        catch (Exception ex)
        {
            this.log.Warning(ex, "Could not read the armoire; keeping the last snapshot");
            state.Errors.Add("armoire");
        }

        try
        {
            var mirage = MirageManager.Instance();
            if (mirage != null && mirage->PrismBoxLoaded)
            {
                var record = new StoredRecord { SeenAt = now };
                var outfits = this.dataManager.GetExcelSheet<MirageStoreSetItem>();
                var ids = mirage->PrismBoxItemIds;
                for (var index = 0; index < ids.Length; index++)
                {
                    var raw = ids[index];
                    if (raw == 0)
                        continue;
                    var hq = raw >= 1_000_000;
                    var id = hq ? raw - 1_000_000 : raw >= 500_000 ? raw - 500_000 : raw;
                    var item = new StoredItem { ItemId = id, Hq = hq };
                    if (outfits.HasRow(id))
                    {
                        // Which slots of the outfit are filled (#39): partial outfits exist since 7.4.
                        item.OutfitSlots = new List<int>();
                        for (var slot = 0; slot < 11; slot++)
                        {
                            if (mirage->IsSetSlotUnlocked((uint)index, slot))
                                item.OutfitSlots.Add(slot);
                        }
                    }

                    record.Items.Add(item);
                }

                entry.GlamourDresser = record;
                changed = true;
            }
        }
        catch (Exception ex)
        {
            this.log.Warning(ex, "Could not read the glamour dresser; keeping the last snapshot");
            state.Errors.Add("glamourDresser");
        }

        if (this.pendingRecommendations.Count > 0 && this.recommendQueue.Count == 0 && this.recommendCurrent == null)
        {
            foreach (var (job, record) in this.pendingRecommendations)
                entry.Recommended[job] = record;
            this.pendingRecommendations.Clear();
            changed = true;
        }

        state.Armoire = entry.Armoire;
        state.GlamourDresser = entry.GlamourDresser;
        state.Recommended = new Dictionary<string, RecommendationRecord>(entry.Recommended);
        return changed;
    }

    /// <summary>The armoire part of the write line (#42): the count with the time of the read it came from.</summary>
    private static string ArmoireSummary(StoredRecord? armoire)
    {
        if (armoire == null)
            return "not seen";
        return $"{armoire.Items.Count} seen {armoire.SeenAt}" + (armoire.Complete ? string.Empty : " (not confirmed complete)");
    }

    private void LoadStored()
    {
        try
        {
            if (!File.Exists(this.storedPath))
                return;

            var loaded = JsonSerializer.Deserialize<Dictionary<string, StoredState>>(File.ReadAllText(this.storedPath), JsonOptions);
            if (loaded == null)
                return;

            foreach (var (id, entry) in loaded)
                this.stored[id] = entry;
        }
        catch (Exception ex)
        {
            this.log.Warning(ex, "Could not load {Path}; starting with no armoire or dresser snapshots", this.storedPath);
        }
    }

    private bool SaddlebagWindowOpen() => this.VisibleAddon("InventoryBuddy") != null;

    private static bool IsInSaddlebag(ItemEntry item) => item.Container
        is nameof(GameInventoryType.SaddleBag1) or nameof(GameInventoryType.SaddleBag2)
        or nameof(GameInventoryType.PremiumSaddleBag1) or nameof(GameInventoryType.PremiumSaddleBag2);

    private static bool RetainerInventoryLoaded()
    {
        var inventoryManager = InventoryManager.Instance();
        if (inventoryManager == null)
            return false;

        var page1 = inventoryManager->GetInventoryContainer(InventoryType.RetainerPage1);
        return page1 != null && page1->IsLoaded;
    }

    private void LoadRetainers()
    {
        try
        {
            if (!File.Exists(this.retainersPath))
                return;

            var loaded = JsonSerializer.Deserialize<Dictionary<string, RetainerRecord>>(File.ReadAllText(this.retainersPath), JsonOptions);
            if (loaded == null)
                return;

            foreach (var (id, record) in loaded)
                this.retainers[id] = record;

            // Drop a record that is an exact copy of a retainer seen earlier: it was saved while the game
            // still showed the other retainer's items (see MergeActiveRetainer).
            foreach (var (id, record) in this.retainers.OrderBy(r => r.Value.SeenAt, StringComparer.Ordinal).ToList())
            {
                var original = this.retainers.FirstOrDefault(r => r.Key != id && r.Value.Items.Count > 0
                    && string.CompareOrdinal(r.Value.SeenAt, record.SeenAt) < 0 && RetainerSnapshotMerger.SameItems(r.Value.Items, record.Items));
                if (original.Value != null)
                {
                    this.retainers.Remove(id);
                    this.log.Warning("Dropped {Name}: a copy of {Other}'s items; open that retainer again", record.Name, original.Value.Name);
                }
            }

            this.log.Information("Loaded {Count} retainers from {Path}", this.retainers.Count, this.retainersPath);
        }
        catch (Exception ex)
        {
            this.log.Warning(ex, "Could not load {Path}; starting with no retainers", this.retainersPath);
        }
    }

    private static void WriteAtomic(string path, string contents)
    {
        var tmp = path + ".tmp";
        File.WriteAllText(tmp, contents);
        File.Move(tmp, path, overwrite: true);
    }
}
