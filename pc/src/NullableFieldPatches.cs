using System.Text.Json;
using Il2CppInterop.Runtime;
using Project.Api;
using UnityEngine;
using BindingFlags = Il2CppSystem.Reflection.BindingFlags;
using FieldInfo = Il2CppSystem.Reflection.FieldInfo;
using NativeObject = Il2CppSystem.Object;
using NativeType = Il2CppSystem.Type;
using Plan = DotAbyss.Local.Pc.NullableFieldPlan<Il2CppSystem.Type, Il2CppSystem.Reflection.FieldInfo>;

namespace DotAbyss.Local.Pc;

internal static class NullableFieldPatches
{
    private sealed class SameType : IEqualityComparer<NativeType>
    {
        public bool Equals(NativeType? left, NativeType? right) => left?.Pointer == right?.Pointer;
        public int GetHashCode(NativeType type) => type.Pointer.GetHashCode();
    }

    private sealed class Access : INullableFieldAccess<NativeType, FieldInfo, NativeObject>
    {
        public bool Assign(NativeObject owner, FieldInfo field, NativeType underlying, JsonElement value)
        {
            var text = value.ValueKind switch
            {
                JsonValueKind.Number or JsonValueKind.True or JsonValueKind.False => value.GetRawText(),
                JsonValueKind.String => value.GetString(),
                _ => null
            };
            if (text is null) return false;
            field.SetValue(owner, underlying.IsEnum
                ? Il2CppSystem.Enum.Parse(underlying, text)
                : Il2CppSystem.Convert.ChangeType(new NativeObject(IL2CPP.ManagedStringToIl2Cpp(text)), underlying,
                    Il2CppSystem.Globalization.CultureInfo.InvariantCulture.Cast<Il2CppSystem.IFormatProvider>()));
            return true;
        }

        public NativeObject? Member(NativeObject owner, FieldInfo field) => field.GetValue(owner);

        public void Store(NativeObject owner, FieldInfo field, NativeObject member) => field.SetValue(owner, member);

        public int Count(NativeObject sequence) => sequence.TryCast<Il2CppSystem.Array>() is { } array
            ? array.Length : sequence.Cast<Il2CppSystem.Collections.ICollection>().Count;

        public NativeObject? Item(NativeObject sequence, int index) => sequence.TryCast<Il2CppSystem.Array>() is { } array
            ? array.GetValue(index) : sequence.Cast<Il2CppSystem.Collections.IList>()[index];

        public void Replace(NativeObject sequence, int index, NativeObject item)
        {
            if (sequence.TryCast<Il2CppSystem.Array>() is { } array) array.SetValue(item, index);
            else sequence.Cast<Il2CppSystem.Collections.IList>()[index] = item;
        }
    }

    private static readonly Plan.Catalog plans = new(Describe, new SameType());
    private static readonly Access access = new();
    private static readonly object gate = new();
    private static readonly NativeType list = Il2CppType.Of<Il2CppSystem.Collections.Generic.List<NativeObject>>().GetGenericTypeDefinition();
    private static readonly NativeType sceneObject = Il2CppType.Of<UnityEngine.Object>();
    private static int failures;

    internal static void Install(Plugin.AddHook add)
    {
        add(typeof(JsonUtility), "FromJsonInternal", new[] { typeof(string), typeof(NativeObject), typeof(NativeType) },
            typeof(NullableFieldPatches), nameof(Parsed), true);
        Verify();
    }

    internal static void Parsed(string __0, NativeType __2, NativeObject __result)
    {
        if (__0 is null || __2 is null || __result is null) return;
        try
        {
            Plan plan;
            lock (gate) plan = plans.For(__2);
            if (plan.IsEmpty || !plan.Mentions(__0)) return;
            using var document = JsonDocument.Parse(__0, new JsonDocumentOptions { MaxDepth = 64 });
            plan.Fill(document.RootElement, __result, access);
        }
        catch (Exception error)
        {
            if (Interlocked.Increment(ref failures) <= 3)
                Plugin.Info("Optional response fields unavailable (" + error.GetType().Name + ").");
        }
    }

    private static IEnumerable<NullableFieldDescription<NativeType, FieldInfo>> Describe(NativeType type)
    {
        for (var owner = type; owner is not null && !Framework(owner.Namespace); owner = owner.BaseType)
            foreach (var field in owner.GetFields(BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly))
            {
                var kind = field.FieldType;
                if (Il2CppSystem.Nullable.GetUnderlyingType(kind) is { } underlying)
                    yield return new(field.Name, field, NullableFieldShape.Value, underlying);
                else if (kind.IsArray || Listed(kind))
                {
                    // Unity reads only one-dimensional arrays and lists.
                    var element = !kind.IsArray ? kind.GetGenericArguments()[0] : kind.GetArrayRank() == 1 ? kind.GetElementType() : null;
                    if (element is not null && Nested(element))
                        yield return new(field.Name, field, NullableFieldShape.Sequence, element, element.IsValueType);
                }
                else if (Nested(kind)) yield return new(field.Name, field, NullableFieldShape.Member, kind, kind.IsValueType);
            }
    }

    private static bool Listed(NativeType type) => type.IsGenericType && type.GetGenericTypeDefinition().Pointer == list.Pointer;

    private static bool Nested(NativeType type) => !type.IsPrimitive && !type.IsEnum && !type.IsArray && !type.IsPointer
        && !Framework(type.Namespace) && !sceneObject.IsAssignableFrom(type);

    private static bool Framework(string? name) => name is not null
        && (name == "System" || name.StartsWith("System.", StringComparison.Ordinal));

    private static void Verify()
    {
        var contents = JsonUtility.FromJson<SkinGachaStatusApiResponseEntity>("{\"contents\":{\"state\":{\"total_draw_count\":2,"
            + "\"next_draw_no\":3,\"next_ticket_amount\":null},\"records\":{\"t_event_bonus_quests\":{\"up\":[{\"id\":1},"
            + "{\"id\":2,\"m_event_bonus_quest_stage_id\":9000000000}]}}}}")?.contents;
        var state = contents?.state;
        var quests = contents?.records?.t_event_bonus_quests?.up;
        if (state is null || quests is null || quests.Length != 2 || state.total_draw_count != 2
            || Read(state, "next_draw_no")?.Unbox<int>() != 3 || Read(state, "next_ticket_amount") is not null
            || Read(quests[0], "m_event_bonus_quest_stage_id") is not null
            || Read(quests[1], "m_event_bonus_quest_stage_id")?.Unbox<long>() != 9000000000)
            throw new InvalidDataException("The native response parser did not keep its optional fields.");
        Plugin.Info("Native optional response fields verified: 5 checks passed.");
    }

    // The generated accessors treat an optional value's storage as an object reference.
    private static NativeObject? Read(NativeObject owner, string name) =>
        (owner.GetIl2CppType().GetField(name) ?? throw new MissingFieldException(owner.GetIl2CppType().FullName, name)).GetValue(owner);
}
