using System.Text.Json;

namespace DotAbyss.Local.Pc;

internal enum NullableFieldShape { Value, Member, Sequence }

internal readonly record struct NullableFieldDescription<TType, TField>(
    string Name, TField Field, NullableFieldShape Shape, TType Inner, bool Copied = false);

internal interface INullableFieldAccess<TType, TField, TObject> where TObject : class
{
    bool Assign(TObject owner, TField field, TType underlying, JsonElement value);
    TObject? Member(TObject owner, TField field);
    void Store(TObject owner, TField field, TObject member);
    int Count(TObject sequence);
    TObject? Item(TObject sequence, int index);
    void Replace(TObject sequence, int index, TObject item);
}

internal sealed class NullableFieldPlan<TType, TField> where TType : notnull
{
    private readonly record struct Step(NullableFieldDescription<TType, TField> Field, NullableFieldPlan<TType, TField>? Inner);

    private readonly List<Step> steps = new();
    private string[]? markers;

    internal bool IsEmpty => steps.Count == 0;

    internal bool Mentions(string json)
    {
        markers ??= Leaves().Select(name => "\"" + name + "\"").ToArray();
        return markers.Any(marker => json.Contains(marker, StringComparison.Ordinal));
    }

    internal int Fill<TObject>(JsonElement json, TObject target, INullableFieldAccess<TType, TField, TObject> access) where TObject : class
    {
        if (json.ValueKind != JsonValueKind.Object) return 0;
        var filled = 0;
        foreach (var (field, inner) in steps)
        {
            if (!json.TryGetProperty(field.Name, out var value)) continue;
            if (inner is null)
            {
                if (value.ValueKind != JsonValueKind.Null && access.Assign(target, field.Field, field.Inner, value)) filled++;
            }
            else if (field.Shape == NullableFieldShape.Member)
            {
                if (value.ValueKind != JsonValueKind.Object || access.Member(target, field.Field) is not { } member) continue;
                var changed = inner.Fill(value, member, access);
                if (changed > 0 && field.Copied) access.Store(target, field.Field, member);
                filled += changed;
            }
            else if (value.ValueKind == JsonValueKind.Array && access.Member(target, field.Field) is { } sequence)
            {
                var count = access.Count(sequence);
                var index = 0;
                foreach (var element in value.EnumerateArray())
                {
                    if (index == count) break;
                    if (access.Item(sequence, index) is { } item)
                    {
                        var changed = inner.Fill(element, item, access);
                        if (changed > 0 && field.Copied) access.Replace(sequence, index, item);
                        filled += changed;
                    }
                    index++;
                }
            }
        }
        return filled;
    }

    private HashSet<string> Leaves()
    {
        var names = new HashSet<string>(StringComparer.Ordinal);
        var seen = new HashSet<NullableFieldPlan<TType, TField>> { this };
        var pending = new Stack<NullableFieldPlan<TType, TField>>(seen);
        while (pending.TryPop(out var plan))
            foreach (var step in plan.steps)
                if (step.Inner is null) names.Add(step.Field.Name);
                else if (seen.Add(step.Inner)) pending.Push(step.Inner);
        return names;
    }

    internal sealed class Catalog
    {
        private readonly Func<TType, IEnumerable<NullableFieldDescription<TType, TField>>> describe;
        private readonly Dictionary<TType, NullableFieldPlan<TType, TField>> plans;

        internal Catalog(Func<TType, IEnumerable<NullableFieldDescription<TType, TField>>> describe, IEqualityComparer<TType>? comparer = null)
        {
            this.describe = describe;
            plans = new(comparer);
        }

        internal NullableFieldPlan<TType, TField> For(TType type)
        {
            if (plans.TryGetValue(type, out var known)) return known;
            var draft = new Dictionary<TType, NullableFieldPlan<TType, TField>>(plans.Comparer);
            var plan = Explore(type, draft);
            Prune(draft.Values.ToHashSet());
            foreach (var (key, value) in draft) plans.Add(key, value);
            return plan;
        }

        private NullableFieldPlan<TType, TField> Explore(TType type, Dictionary<TType, NullableFieldPlan<TType, TField>> draft)
        {
            if (plans.TryGetValue(type, out var known) || draft.TryGetValue(type, out known)) return known;
            var plan = new NullableFieldPlan<TType, TField>();
            draft.Add(type, plan);
            foreach (var field in describe(type))
                plan.steps.Add(new Step(field, field.Shape == NullableFieldShape.Value ? null : Explore(field.Inner, draft)));
            return plan;
        }

        private static void Prune(HashSet<NullableFieldPlan<TType, TField>> draft)
        {
            var reaching = new HashSet<NullableFieldPlan<TType, TField>>();
            bool Reaches(Step step) => step.Inner is null || reaching.Contains(step.Inner) || !draft.Contains(step.Inner) && !step.Inner.IsEmpty;
            for (var grew = true; grew;)
            {
                grew = false;
                foreach (var plan in draft)
                    if (!reaching.Contains(plan) && plan.steps.Exists(Reaches)) grew = reaching.Add(plan);
            }
            foreach (var plan in draft) plan.steps.RemoveAll(step => !Reaches(step));
        }
    }
}
