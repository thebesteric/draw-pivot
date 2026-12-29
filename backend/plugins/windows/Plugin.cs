using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using Autodesk.AutoCAD.Runtime;
using Acad = Autodesk.AutoCAD.ApplicationServices.Core.Application;

[assembly: CommandClass(typeof(DrawPivot.Plugin))]
[assembly: ExtensionApplication(typeof(DrawPivot.Plugin))]

namespace DrawPivot;

public sealed class Plugin : IExtensionApplication
{
    private static readonly string Root = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "DrawPivot", "jobs");
    private static bool busy;
    private static long nextPoll;
    private static long nextHeartbeat;

    public void Initialize() => Message("DPSTART to process local jobs, DPSTOP to stop.");
    public void Terminate() => Acad.Idle -= Poll;

    private static void Message(string text) =>
        Acad.DocumentManager.MdiActiveDocument?.Editor.WriteMessage("\nDraw Pivot: " + text);

    [CommandMethod("DPSTART")]
    public static void Start()
    {
        Directory.CreateDirectory(Root);
        Acad.Idle -= Poll;
        Acad.Idle += Poll;
        Message("Listening at " + Root);
    }

    [CommandMethod("DPSTOP")]
    public static void Stop()
    {
        Acad.Idle -= Poll;
        Message("Stopped.");
    }

    private static void Poll(object? sender, EventArgs args)
    {
        if (busy || Environment.TickCount64 < nextPoll ||
            Acad.DocumentManager.MdiActiveDocument?.Editor.IsQuiescent != true) return;
        busy = true;
        try
        {
            if (Environment.TickCount64 >= nextHeartbeat)
            {
                File.WriteAllText(Path.Combine(Root, "plugin.heartbeat"), Environment.ProcessId.ToString());
                nextHeartbeat = Environment.TickCount64 + 5000;
            }
            Job.RunOne(Root, Draw);
        }
        catch (System.Exception e)
        {
            Stop();
            Message(e.Message);
        }
        finally
        {
            nextPoll = Environment.TickCount64 + 1000;
            busy = false;
        }
    }

    private static void Draw(string input, string staging, Operation[] operations)
    {
        // Use a side database. The document on the user's screen stays untouched.
        using var db = new Database(false, true);
        db.ReadDwgFile(input, FileOpenMode.OpenForReadAndAllShare, false, "");
        db.CloseInput(true);
        if (db.Insunits != UnitsValue.Millimeters)
            throw new InvalidDataException("Expected INSUNITS=4 (mm).");
        var previous = HostApplicationServices.WorkingDatabase;
        try
        {
            HostApplicationServices.WorkingDatabase = db;
            using (var tx = db.TransactionManager.StartTransaction())
            {
                var layers = (LayerTable)tx.GetObject(db.LayerTableId, OpenMode.ForWrite);
                foreach (var name in new[] { "DP-WALL", "DP-DIM" })
                {
                    if (layers.Has(name))
                        throw new InvalidDataException("Reserved layer exists: " + name);
                    using var layer = new LayerTableRecord { Name = name };
                    layers.Add(layer);
                    tx.AddNewlyCreatedDBObject(layer, true);
                }
                var blocks = (BlockTable)tx.GetObject(db.BlockTableId, OpenMode.ForRead);
                var model = (BlockTableRecord)tx.GetObject(blocks[BlockTableRecord.ModelSpace],
                                                            OpenMode.ForWrite);
                foreach (var op in operations)
                {
                    using var entity = Create(db, op);
                    entity.Layer = op.Kind == 'W' ? "DP-WALL" : "DP-DIM";
                    model.AppendEntity(entity);
                    tx.AddNewlyCreatedDBObject(entity, true);
                }
                tx.Commit();
            }
            db.SaveAs(staging, DwgVersion.Current);
        }
        finally { HostApplicationServices.WorkingDatabase = previous; }
    }

    private static Entity Create(Database db, Operation op)
    {
        var p = op.XY;
        if (op.Kind == 'D')
            return new AlignedDimension(new Point3d(p[0], p[1], 0), new Point3d(p[2], p[3], 0),
                new Point3d(p[4], p[5], 0), "", db.Dimstyle);
        var wall = new Polyline(4);
        for (var i = 0; i < 4; i++)
            wall.AddVertexAt(i, new Point2d(p[2*i], p[2*i + 1]), 0, 0, 0);
        wall.Closed = true;
        return wall;
    }
}
