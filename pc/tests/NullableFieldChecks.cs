using System.Text.Json;
using DotAbyss.Local.Pc;

internal static class NullableFieldChecks
{
    private sealed class Kind
    {
        internal readonly List<NullableFieldDescription<Kind, string>> Fields = new();
        internal int Described;
        internal bool Broken;

        internal Kind Value(string name)
        {
            Fields.Add(new(name, name, NullableFieldShape.Value, this));
            return this;
        }

        internal Kind Member(string name, Kind inner, bool copied = false)
        {
            Fields.Add(new(name, name, NullableFieldShape.Member, inner, copied));
            return this;
        }

        internal Kind Sequence(string name, Kind inner, bool copied = false)
        {
            Fields.Add(new(name, name, NullableFieldShape.Sequence, inner, copied));
            return this;
        }
    }

    private sealed class Access : INullableFieldAccess<Kind, string, object>
    {
        internal readonly List<string> Written = new();

        public bool Assign(object owner, string field, Kind underlying, JsonElement value)
        {
            if (value.ValueKind != JsonValueKind.Number) return false;
            ((Dictionary<string, object?>)owner)[field] = value.GetInt64();
            return true;
        }

        public object? Member(object owner, string field) => ((Dictionary<string, object?>)owner).GetValueOrDefault(field);

        public void Store(object owner, string field, object member) => Written.Add(field);

        public int Count(object sequence) => ((List<object?>)sequence).Count;

        public object? Item(object sequence, int index) => ((List<object?>)sequence)[index];

        public void Replace(object sequence, int index, object item) => Written.Add("#" + index);
    }

    private static Dictionary<string, object?> Node(params (string Name, object? Value)[] members) =>
        members.ToDictionary(member => member.Name, member => member.Value);

    private static IEnumerable<NullableFieldDescription<Kind, string>> Describe(Kind kind)
    {
        kind.Described++;
        return kind.Broken ? throw new InvalidOperationException("The type cannot be read.") : kind.Fields;
    }

    internal static void Run()
    {
        var checks = 0;
        void Check(bool condition, string description)
        {
            if (!condition) throw new InvalidOperationException(description);
            checks++;
        }
        int Fill(NullableFieldPlan<Kind, string> plan, string json, object target, Access? access = null)
        {
            using var document = JsonDocument.Parse(json);
            return plan.Fill(document.RootElement, target, access ?? new Access());
        }

        var plain = new Kind();
        var state = new Kind().Value("next_draw_no").Value("next_ticket_amount");
        var quest = new Kind().Value("stage");
        var quests = new Kind().Sequence("up", quest);
        var records = new Kind().Member("t_quests", quests).Member("t_plain", plain);
        var contents = new Kind().Member("state", state).Member("records", records).Member("plain", plain);
        var response = new Kind().Member("contents", contents);
        var plans = new NullableFieldPlan<Kind, string>.Catalog(Describe);

        Check(plans.For(plain).IsEmpty && !plans.For(plain).Mentions("{\"next_draw_no\":1}"), "A type without optional values needs no plan.");
        var plan = plans.For(response);
        Check(!plan.IsEmpty && ReferenceEquals(plan, plans.For(response)), "A plan is built once for its type.");
        Check(new[] { response, contents, state, records, quests, quest, plain }.All(kind => kind.Described == 1), "Every type is described once.");
        Check(plan.Mentions("{\"next_draw_no\":1}") && plan.Mentions("{ \"stage\" : 1 }"), "Reachable optional values are recognized in the text.");
        Check(!plan.Mentions("{\"t_plain\":{},\"plain\":{},\"up\":[],\"next_draw_number\":1}"), "Members that lead to no optional value are not looked for.");

        var first = Node();
        var second = Node();
        var held = Node();
        var target = Node(("contents", Node(("state", held), ("plain", Node()),
            ("records", Node(("t_quests", Node(("up", new List<object?> { first, second }))), ("t_plain", Node()))))));
        var filled = Fill(plan, "{\"contents\":{\"state\":{\"next_draw_no\":3,\"next_ticket_amount\":null,\"is_completed\":0},\"plain\":{\"stage\":9},"
            + "\"records\":{\"t_plain\":{\"stage\":9},\"t_quests\":{\"up\":[{\"id\":1},{\"stage\":7},{\"stage\":8}]}}}}", target);
        Check(filled == 2 && held.Count == 1 && (long)held["next_draw_no"]! == 3, "A present value is stored and an absent one stays empty.");
        Check(first.Count == 0 && (long)second["stage"]! == 7, "Sequence items are filled by position, up to the items that exist.");

        Check(Fill(plan, "{\"contents\":{\"records\":{\"t_quests\":{\"up\":[{\"stage\":1}]}}}}", Node(("contents", Node()))) == 0, "A missing member is passed over.");
        Check(Fill(plan, "{\"contents\":{\"state\":{\"next_draw_no\":1}}}", Node(("contents", Node(("state", null))))) == 0, "A member left empty is passed over.");
        foreach (var json in new[] { "[]", "7", "{\"contents\":5}", "{\"contents\":{\"state\":[]}}", "{\"contents\":{\"records\":{\"t_quests\":{\"up\":{}}}}}",
                     "{\"contents\":{\"state\":{\"next_draw_no\":\"3\"}}}", "{\"contents\":{\"state\":{\"next_draw_no\":{}}}}" })
            Check(Fill(plan, json, target) == 0, "Values of another shape are left alone.");
        var sparse = Node(("up", new List<object?> { null, Node() }));
        Check(Fill(plans.For(quests), "{\"up\":[{\"stage\":1},{\"stage\":2}]}", sparse) == 1
            && (long)((Dictionary<string, object?>)((List<object?>)sparse["up"]!)[1]!)["stage"]! == 2, "An empty sequence item is passed over.");

        var tree = new Kind();
        tree.Value("value").Sequence("children", tree).Member("parent", tree);
        var leaf = Node();
        var branch = Node(("children", new List<object?> { leaf }));
        var root = Node(("children", new List<object?> { branch }), ("parent", Node()));
        Check(Fill(plans.For(tree), "{\"value\":1,\"parent\":{\"value\":4},\"children\":[{\"value\":2,\"children\":[{\"value\":3}]}]}", root) == 4
            && (long)root["value"]! == 1 && (long)branch["value"]! == 2 && (long)leaf["value"]! == 3, "A type that contains itself is followed as deep as the text goes.");

        var loop = new Kind();
        loop.Member("next", loop);
        Check(plans.For(loop).IsEmpty, "A cycle without optional values needs no plan.");
        var left = new Kind();
        var right = new Kind().Member("left", left).Value("value");
        left.Member("right", right);
        Check(!plans.For(left).IsEmpty && plans.For(left).Mentions("\"value\"") && !plans.For(right).IsEmpty, "Types that refer to each other share their optional values.");
        var outer = new Kind().Member("left", left).Member("loop", loop);
        Check(plans.For(outer).Mentions("\"value\"") && Fill(plans.For(outer), "{\"loop\":{\"next\":{}},\"left\":{\"right\":{\"value\":5}}}",
            Node(("loop", Node(("next", Node()))), ("left", Node(("right", Node()))))) == 1, "A later type reuses the plans built before it.");

        var point = new Kind().Value("x");
        var holder = new Kind().Member("point", point, true).Member("spare", point, true).Sequence("points", point, true);
        var access = new Access();
        Check(Fill(plans.For(holder), "{\"point\":{\"x\":1},\"spare\":{\"y\":1},\"points\":[{},{\"x\":2}]}",
            Node(("point", Node()), ("spare", Node()), ("points", new List<object?> { Node(), Node() })), access) == 2
            && access.Written.SequenceEqual(new[] { "point", "#1" }), "Only changed copies are written back.");

        var broken = new Kind { Broken = true };
        var owner = new Kind().Member("inner", broken).Value("value");
        try
        {
            plans.For(owner);
            throw new InvalidOperationException("An unreadable type was planned.");
        }
        catch (InvalidOperationException error) when (error.Message == "The type cannot be read.") { checks++; }
        broken.Broken = false;
        broken.Value("late");
        Check(plans.For(owner).Mentions("\"late\"") && owner.Described == 2, "A failed plan is built again from the start.");
        Console.WriteLine($"Nullable response fields: {checks} checks passed.");
    }
}
