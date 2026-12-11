using Absf;
using Absf.Api;
using Absf.DmmPlatforms;
using Cysharp.Threading.Tasks;
using Il2CppInterop.Runtime;
using Project.Api;
using UnityEngine;
using System.Runtime.CompilerServices;
using GameCancellationToken = Il2CppSystem.Threading.CancellationToken;

namespace DotAbyss.Local.Pc;

internal static class LoginPatches
{
    internal static void Install(Plugin.AddHook add)
    {
        add(typeof(DmmSdk), "Initialize", new[] { typeof(GameCancellationToken), typeof(Il2CppSystem.Action), typeof(Il2CppSystem.Action) }, typeof(LoginPatches), nameof(Initialize));
        add(typeof(DmmSdkUnityIap), "Initialize", new[] { typeof(DmmMarketingIdData), typeof(GameCancellationToken), typeof(Il2CppSystem.Action), typeof(Il2CppSystem.Action) }, typeof(LoginPatches), nameof(InitializeIap));
        VerifyNativeType<GameCancellationToken>();
        VerifyNativeType<Project.DmmGamePlayerCommandLineUtil>();
        VerifyNativeType<UniTask<string>>();
        VerifyNativeType<VersionEntity>();
        VerifyNativeType<RootLoginResponseEntity>();
        VerifyNativeType<Project.LoginResultModel>();
        // The platform login entry is inlined into its caller, so its uuid source is the outermost call a hook still reaches.
        add(typeof(Project.Login), "FetchRawUuidAsync", new[] { typeof(GameCancellationToken), typeof(Project.DmmGamePlayerCommandLineUtil) }, typeof(LoginPatches), nameof(LocalUuid));
        add(typeof(Project.Login), "FetchRawUuidFollowingPlatformAsync", new[] { typeof(GameCancellationToken) }, typeof(LoginPatches), nameof(LocalUuid));
        add(typeof(Project.LoginResultModel), "Create", new[] { typeof(VersionEntity), typeof(RootLoginResponseEntity), typeof(string) }, typeof(LoginPatches), nameof(LoggedIn));
    }

    private static void VerifyNativeType<T>()
    {
        var name = typeof(T).FullName ?? typeof(T).Name;
        Plugin.Info("Native type initialization: " + name);
        RuntimeHelpers.RunClassConstructor(typeof(T).TypeHandle);
        var available = Il2CppClassPointerStore<T>.NativeClassPtr != IntPtr.Zero;
        Plugin.Info($"Native type initialized: {name}, class_available={available}");
        if (!available) throw new TypeLoadException("A required local login type has no native class.");
    }

    internal static bool Initialize(GameCancellationToken __0, Il2CppSystem.Action? __1, Il2CppSystem.Action? __2, ref UniTask __result)
        => InitializeCore("DmmSdk.Initialize", __0, __1, __2, ref __result);

    internal static bool InitializeIap(GameCancellationToken __1, Il2CppSystem.Action? __2, Il2CppSystem.Action? __3, ref UniTask __result)
        => InitializeCore("DmmSdkUnityIap.Initialize", __1, __2, __3, ref __result);

    private static bool InitializeCore(string scope, GameCancellationToken cancellation, Il2CppSystem.Action? onSuccess,
        Il2CppSystem.Action? onError, ref UniTask result)
    {
        try
        {
            NativeCallDiagnostics.CheckCancellation(scope, cancellation, onSuccess, onError);
            Plugin.Session.Get();
            Plugin.Session.RegisterRuntime(RuntimeConfig.GetAppVersionCode(), RuntimeConfig.GetBundleVersion(), Application.version);
            result = UniTask.CompletedTask;
            onSuccess?.Invoke();
            Plugin.Report("local_platform_initialized", new { application_version = Application.version });
        }
        catch (Exception error) { Plugin.Stop(error); }
        return false;
    }

    internal static bool LocalUuid(GameCancellationToken __0, ref UniTask<string> __result)
    {
        try
        {
            __0.ThrowIfCancellationRequested();
            __result = new UniTask<string>(Plugin.Session.Get().Uuid);
        }
        catch (Exception error) { Plugin.Stop(error); }
        return false;
    }

    internal static void LoggedIn(RootLoginResponseEntity? __1, string? __2)
    {
        try
        {
            if (__1 is null) throw new InvalidDataException("The native login returned no contents.");
            Plugin.Session.VerifyGameLogin(__1.user_id, __1.uuid, __1.token, __1.token_status, __2);
            Plugin.Info("Native login returned the local identity.");
            Plugin.Report("native_login_returned", new { local_user_id = __1.user_id, home_ready = false });
        }
        catch (Exception error) { Plugin.Stop(error); }
    }
}
