using Project.Api;
using Project.Common;
using Project.IdleExploration;
using Project.Outgame;
using Project.User;
using GameCancellationToken = Il2CppSystem.Threading.CancellationToken;

namespace DotAbyss.Local.Pc;

internal static class IdleExplorationLifecyclePatches
{
    private static int skippedCallbacks;
    private static int cancellationFailures;
    private static int knownLevel;

    internal static void Install(Plugin.AddHook add)
    {
        add(typeof(CharaContainer), "SetAttachment", new[] { typeof(CharacterAttachmentAssetData) },
            typeof(IdleExplorationLifecyclePatches), nameof(SetAttachment));
        add(typeof(IdleExplorationStageView), "UpdateView", new[] { typeof(IdleExplorationStageModel), typeof(GameCancellationToken) },
            typeof(IdleExplorationLifecyclePatches), nameof(UpdateView));
        add(typeof(IdleExplorationStageView), "OnDestroy", Type.EmptyTypes,
            typeof(IdleExplorationLifecyclePatches), nameof(Destroy));
        add(typeof(IdleExplorationStatusesDataStore), "Apply", new[] { typeof(RecordEntity) },
            typeof(IdleExplorationLifecyclePatches), nameof(StatusApplied), true);
        add(typeof(IdleExplorationLogData), "SetPendingExplorationLvUpPopup", new[] { typeof(ExplorationLvUpPopupModel) },
            typeof(IdleExplorationLifecyclePatches), nameof(LevelUp));
    }

    internal static void StatusApplied(IdleExplorationStatusesDataStore __instance)
    {
        if (!Plugin.Active || knownLevel > 0 || __instance?.DataList is not { Count: > 0 }) return;
        knownLevel = __instance.GetLevel();
    }

    // The response parser always creates the level object, and background polls can consume a real increase.
    internal static bool LevelUp(ExplorationLvUpPopupModel __0)
    {
        if (!Plugin.Active || __0 is null) return true;
        var before = knownLevel > 0 ? knownLevel : __0.Before;
        if (__0.After > 0) knownLevel = __0.After;
        if (before <= 0 || __0.After <= before) return false;
        __0.Before = before;
        return true;
    }

    internal static bool SetAttachment(CharaContainer __instance, CharacterAttachmentAssetData __0)
    {
        if (!Plugin.Active) return true;
        // Unity can destroy a native object while its managed proxy remains non-null.
        if ((__instance is not null && !__instance) || (__0 is not null && !__0))
        {
            LogSkipped("character attachment");
            return false;
        }
        return true;
    }

    internal static bool UpdateView(IdleExplorationStageView __instance, GameCancellationToken __1)
    {
        if (!Plugin.Active) return true;
        if ((__instance is not null && !__instance) || (__1 is not null && __1.IsCancellationRequested))
        {
            LogSkipped("exploration update");
            return false;
        }
        return true;
    }

    internal static void Destroy(IdleExplorationStageView __instance)
    {
        if (!Plugin.Active || __instance is null) return;
        try
        {
            var cancellation = __instance._cts;
            if (cancellation is not null && !cancellation.IsCancellationRequested) cancellation.Cancel();
        }
        catch (Exception error)
        {
            if (Interlocked.Increment(ref cancellationFailures) <= 3)
                Plugin.Info("Exploration cleanup cancellation failed (" + error.GetType().Name + ").");
        }
    }

    private static void LogSkipped(string operation)
    {
        if (Interlocked.Increment(ref skippedCallbacks) <= 8)
            Plugin.Info("Skipped expired " + operation + " callback.");
    }
}
