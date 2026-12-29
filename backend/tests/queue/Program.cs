using DrawPivot;

// Exercise the actual job runner without loading AutoCAD. Never produce a real drawing.
var calls = 0;
for (var i = 0; i < 5; i++)
{
    Job.RunOne(args[0], (input, staging, ops) =>
    {
        calls++;
        if (File.ReadAllText(input) != "AC1032-test")
            throw new InvalidDataException("Only synthetic fixtures accepted.");
        if (ops[0].Kind != 'W' || ops[0].XY[1] != 100 || ops[^1].Kind != 'D' ||
            ops[^1].XY[4] != 6600 || ops.Length != 6)
            throw new InvalidDataException("Unexpected plan.");
        File.WriteAllText(staging, "queue-test");
    });
}
return calls == 1 ? 0 : 1;
