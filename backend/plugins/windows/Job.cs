using System.Globalization;
using System.Text.Json;

namespace DrawPivot;

internal record Operation(char Kind, double[] XY);

internal static class Job
{
    internal static Operation[] Parse(string[] lines)
    {
        var header = lines.FirstOrDefault()?.Split(' ');
        if (header is not ["DP1", var text] ||
            !int.TryParse(text, NumberStyles.None, CultureInfo.InvariantCulture, out int count) ||
            count is < 1 or > 5000 || count != lines.Length - 1)
            throw new InvalidDataException("Invalid plan header or record count.");

        return lines.Skip(1).Select(line =>
        {
            var fields = line.Split(' ');
            if (!((fields[0] == "W" && fields.Length == 9) ||
                  (fields[0] == "D" && fields.Length == 7)))
                throw new InvalidDataException("Invalid operation.");
            var coords = fields.Skip(1).Select(field =>
            {
                const NumberStyles style = NumberStyles.AllowLeadingSign | NumberStyles.AllowDecimalPoint;
                if (!double.TryParse(field, style, CultureInfo.InvariantCulture, out var value) ||
                    !double.IsFinite(value) || Math.Abs(value) > 1e9)
                    throw new InvalidDataException("Invalid coordinate.");
                return value;
            }).ToArray();
            return new Operation(fields[0][0], coords);
        }).ToArray();
    }

    // Moving ready to running is the claim. A crashed job is never auto-replayed.
    internal static void RunOne(string root, Action<string, string, Operation[]> draw)
    {
        foreach (var dir in Directory.EnumerateDirectories(root, "dp-*"))
        {
            var name = Path.GetFileName(dir);
            if (!Guid.TryParseExact(name[3..], "N", out _) ||
                (File.GetAttributes(dir) & FileAttributes.ReparsePoint) != 0)
                continue;
            var ready = Path.Combine(dir, "ready");
            var running = Path.Combine(dir, "running");
            var status = Path.Combine(dir, "status.json");
            if (!File.Exists(ready) || File.Exists(status)) continue;
            try { File.Move(ready, running); }
            catch (IOException) { continue; }

            string result;
            try
            {
                var input = Path.Combine(dir, name + ".dwg");
                var plan = Path.Combine(dir, name + ".dpp");
                var output = Path.Combine(dir, "result.dwg");
                var staging = Path.Combine(dir, "working.dwg");
                if (File.Exists(output) || File.Exists(staging) ||
                    new FileInfo(plan).Length > 1_000_000 ||
                    ((File.GetAttributes(input) | File.GetAttributes(plan)) & FileAttributes.ReparsePoint) != 0)
                    throw new IOException("Invalid job files or existing result.");
                var ops = Parse(File.ReadAllLines(plan));
                draw(input, staging, ops);
                File.Move(staging, output);
                result = JsonSerializer.Serialize(new { ok = true, count = ops.Length, file = "result.dwg" });
            }
            catch (Exception error)
            {
                result = JsonSerializer.Serialize(new { ok = false, error = error.Message });
            }
            File.WriteAllText(Path.Combine(dir, "status.tmp"), result);
            File.Move(Path.Combine(dir, "status.tmp"), status);
            File.Delete(running);
            return;
        }
    }
}
