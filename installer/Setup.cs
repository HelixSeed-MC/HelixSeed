using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Threading.Tasks;
using System.Windows.Forms;

[assembly: AssemblyTitle("HelixSeed Setup")]
[assembly: AssemblyProduct("HelixSeed")]
[assembly: AssemblyVersion("0.9.0.1")]
[assembly: AssemblyInformationalVersion("0.9.0-beta.1")]

namespace HelixSeed {
class Option : CheckBox {
    protected override void OnPaint(PaintEventArgs e) {
        e.Graphics.Clear(BackColor);
        e.Graphics.SmoothingMode=SmoothingMode.AntiAlias;
        Color edge=Focused ? Color.White : Setup.Line;
        Setup.Box(e.Graphics,1,5,17,17,Checked ? Setup.Green : Color.FromArgb(10,10,10),
            Checked ? Setup.Green : edge);
        if(Checked) using(var pen=new Pen(Color.FromArgb(17,17,17),2)) {
            e.Graphics.DrawLines(pen,new Point[]{new Point(5,13),new Point(9,17),new Point(15,10)});
        }
        TextRenderer.DrawText(e.Graphics,Text.Trim(),Font,new Rectangle(27,0,Width-28,Height),
            ForeColor,TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine);
        if(Focused && ShowFocusCues) ControlPaint.DrawFocusRectangle(e.Graphics,ClientRectangle);
    }
}
class ActionButton : Button {
    public bool Primary;
    public ActionButton() {
        FlatStyle = FlatStyle.Flat;
        FlatAppearance.BorderSize = 0;
        Cursor = Cursors.Hand;
    }
    protected override void OnPaint(PaintEventArgs e) {
        bool hot = ClientRectangle.Contains(PointToClient(MousePosition));
        Color bg = Primary ? (hot ? Color.Gainsboro : Color.White) :
            (hot ? Color.FromArgb(43,46,46) : Color.FromArgb(22,22,22));
        e.Graphics.Clear(Parent.BackColor);
        Setup.Box(e.Graphics, 0,0,Width-1,Height-1,bg,
            Focused ? Setup.Green : Primary ? bg : Setup.Line);
        TextRenderer.DrawText(e.Graphics,Text,Font,ClientRectangle,
            Primary ? Color.Black : ForeColor,TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
    }
}

public class Setup : Form {
    static readonly Color Bg = Color.FromArgb(10,10,10), PanelColor = Color.FromArgb(17,17,17),
        TextColor = Color.FromArgb(230,230,230), Muted = Color.FromArgb(172,179,179);
    internal static readonly Color Green = Color.FromArgb(111,191,138), Line = Color.FromArgb(52,56,56);
    readonly Font heading = new Font("Segoe UI",18,FontStyle.Bold);
    readonly Font bold = new Font("Segoe UI",10,FontStyle.Bold);
    readonly Font small = new Font("Segoe UI",9);
    readonly Bitmap mark = new Bitmap(typeof(Setup).Assembly.GetManifestResourceStream("logo.png"));
    readonly TextBox path = new TextBox(), log = new TextBox();
    readonly CheckBox desktop = new Option(), menu = new Option(), source = new Option();
    readonly ActionButton browse, primary, secondary, details;
    readonly string version = FileVersionInfo.GetVersionInfo(typeof(Setup).Assembly.Location).ProductVersion;
    readonly long size;
    int stage;
    double fraction;
    string status = "", installed = "";
    bool busy;

    [STAThread]
    public static void Main() {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new Setup());
    }
    [System.Runtime.InteropServices.DllImport("dwmapi.dll")]
    static extern int DwmSetWindowAttribute(IntPtr handle,int attribute,ref int value,int size);
    protected override void OnHandleCreated(EventArgs e) {
        base.OnHandleCreated(e);
        int dark=1;
        DwmSetWindowAttribute(Handle,20,ref dark,sizeof(int));
    }
    public Setup() {
        Text = "HelixSeed Setup";
        Icon = Icon.ExtractAssociatedIcon(typeof(Setup).Assembly.Location);
        BackColor = Bg;
        ForeColor = TextColor;
        Font = new Font("Segoe UI",10);
        ClientSize = new Size(864,540);
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        DoubleBuffered = true;
        using (var zip = Archive("app.zip")) size = zip.Entries.Sum(entry => entry.Length);
        path.SetBounds(292,222,412,24);
        path.BackColor = Bg;
        path.ForeColor = TextColor;
        path.BorderStyle = BorderStyle.None;
        path.Text = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                 "Programs","HelixSeed","app");
        Controls.Add(path);
        browse = ButtonAt("Browse…",726,213,94,false,Choose);
        AddOption(desktop,"Create a desktop shortcut",302,true);
        AddOption(menu,"Add HelixSeed to the Start menu",335,true);
        AddOption(source,"Include a copy of the source code",368,false);
        details = ButtonAt("View log",24,482,100,false,ToggleLog);
        secondary = ButtonAt("Cancel",574,482,122,false,Secondary);
        primary = ButtonAt("Install",708,482,132,true,Primary);
        AcceptButton = primary;
        log.SetBounds(28,542,808,113);
        log.Multiline = true;
        log.ReadOnly = true;
        log.Visible = false;
        log.ScrollBars = ScrollBars.Vertical;
        log.BorderStyle = BorderStyle.None;
        log.Font = new Font("Consolas",9);
        log.BackColor = Bg;
        log.ForeColor = Muted;
        Controls.Add(log);
        Log("HelixSeed " + version + "   |   Windows x64");
        FormClosing += (s,e) => { if (busy && e.CloseReason == CloseReason.UserClosing) e.Cancel = true; };
    }
    void AddOption(CheckBox item,string text,int y,bool selected) {
        item.SetBounds(281,y,510,28);
        item.Text = "  " + text;
        item.Checked = selected;
        item.BackColor = PanelColor;
        item.FlatStyle = FlatStyle.Flat;
        item.FlatAppearance.CheckedBackColor = Green;
        item.Cursor = Cursors.Hand;
        Controls.Add(item);
    }
    ActionButton ButtonAt(string text,int x,int y,int w,bool accent,EventHandler click) {
        var b = new ActionButton { Text=text, Primary=accent, Font=accent ? bold : Font };
        b.SetBounds(x,y,w,36);
        b.Click += click;
        Controls.Add(b);
        return b;
    }
    internal static void Box(Graphics g,int x,int y,int w,int h,Color fill,Color edge) {
        using (var p = new GraphicsPath())
        using (var brush = new SolidBrush(fill))
        using (var pen = new Pen(edge)) {
            p.AddArc(x,y,12,12,180,90);
            p.AddArc(x+w-12,y,12,12,270,90);
            p.AddArc(x+w-12,y+h-12,12,12,0,90);
            p.AddArc(x,y+h-12,12,12,90,90);
            p.CloseFigure();
            g.FillPath(brush,p);
            g.DrawPath(pen,p);
        }
    }
    void LabelAt(Graphics g,string text,int x,int y,int width,Font font,Color color,int height=26) {
        TextRenderer.DrawText(g,text,font,new Rectangle(x,y,width,height),color,
            TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine |
            TextFormatFlags.NoPrefix | TextFormatFlags.PathEllipsis);
    }
    void Check(Graphics g,int x,int y,int radius) {
        using (var brush = new SolidBrush(Color.FromArgb(28,53,37)))
        using (var pen = new Pen(Green,2)) {
            g.FillEllipse(brush,x-radius,y-radius,2*radius,2*radius);
            g.DrawLines(pen,new Point[]{new Point(x-radius/2,y),new Point(x-radius/8,y+radius/3),
                new Point(x+radius/2,y-radius/3)});
        }
    }
    static string MB(long bytes) { return (bytes/1048576d).ToString("N1")+" MB"; }
    protected override void OnPaint(PaintEventArgs e) {
        base.OnPaint(e);
        var g=e.Graphics;
        g.SmoothingMode=SmoothingMode.AntiAlias;
        g.InterpolationMode = InterpolationMode.HighQualityBicubic;
        g.PixelOffsetMode = PixelOffsetMode.HighQuality;
        g.DrawImage(mark,new Rectangle(24,18,32,32));
        g.PixelOffsetMode = PixelOffsetMode.Default;
        LabelAt(g,"HelixSeed Setup",65,21,250,bold,TextColor);
        LabelAt(g,"Windows x64     /     "+version,617,21,230,small,Muted);
        using (var pen=new Pen(Line)) {
            g.DrawLine(pen,0,67,864,67);
            g.DrawLine(pen,0,459,864,459);
            g.DrawLine(pen,44,124,44,232);
            g.DrawLine(pen,24,333,222,333);
        }
        string[] names={"Options","Installation","Finish"};
        for (int i=0;i<3;i++) {
            int y=124+i*54;
            if (i<stage || stage==2) Check(g,44,y,14);
            else {
                g.FillEllipse(i==stage ? Brushes.White : Brushes.Black,30,y-14,28,28);
                using (var pen=new Pen(i==stage ? Color.White : Line)) g.DrawEllipse(pen,30,y-14,28,28);
                TextRenderer.DrawText(g,(i+1).ToString(),small,new Rectangle(30,y-14,28,28),
                    i==stage ? Bg : Muted,TextFormatFlags.HorizontalCenter|TextFormatFlags.VerticalCenter);
            }
            LabelAt(g,names[i],70,y-13,156,i==stage ? bold : Font,i==stage ? TextColor : Muted);
        }
        LabelAt(g,"Minecraft Java Edition",25,349,204,bold,TextColor);
        LabelAt(g,"26.1 – 26.4.1",25,374,200,Font,Muted);
        LabelAt(g,"CUDA  /  OpenCL",25,401,200,small,Muted);
        Box(g,248,90,592,346,PanelColor,Line);
        if(stage==0) {
            LabelAt(g,"Install HelixSeed",276,108,530,heading,TextColor,40);
            LabelAt(g,"For your Windows account  ·  "+MB(size)+" for the app",278,149,535,Font,Muted);
            LabelAt(g,"Destination folder",278,184,520,bold,TextColor);
            Box(g,279,213,436,36,Bg,Line);
            LabelAt(g,"Installation options",278,269,520,bold,TextColor);
        } else {
            bool done=stage==2;
            if(done) Check(g,302,147,24);
            LabelAt(g,done ? "HelixSeed is ready" : "Installing HelixSeed",done?338:278,126,482,heading,TextColor,42);
            LabelAt(g,done ? "Installation complete" : status,278,198,532,bold,done?Green:TextColor);
            Box(g,280,239,526,12,Line,Line);
            if(fraction>0) Box(g,280,239,Math.Max(12,(int)(526*fraction)),12,Green,Green);
            LabelAt(g,MB((long)(size*fraction))+" of "+MB(size),278,259,380,Font,Muted);
            LabelAt(g,fraction.ToString("P0"),744,259,80,bold,TextColor);
            LabelAt(g,"Destination folder",278,319,525,bold,TextColor);
            LabelAt(g,installed,278,348,530,Font,Muted);
        }
    }
    static ZipArchive Archive(string name) {
        return new ZipArchive(Assembly.GetExecutingAssembly().GetManifestResourceStream(name),ZipArchiveMode.Read);
    }
    void Choose(object sender,EventArgs e) {
        using(var dialog=new FolderBrowserDialog { Description="Choose a parent folder for HelixSeed" }) {
            if(dialog.ShowDialog(this)==DialogResult.OK) path.Text=Path.Combine(dialog.SelectedPath,"HelixSeed");
        }
    }
    void Log(string message) { log.AppendText(message+Environment.NewLine); }
    void ToggleLog(object sender,EventArgs e) {
        bool show=!log.Visible;
        ClientSize=new Size(864,show?675:540);
        log.Visible=show;
        details.Text=show?"Hide log":"View log";
        var screen=Screen.FromControl(this).WorkingArea;
        if(Bottom>screen.Bottom) Top=Math.Max(screen.Top,screen.Bottom-Height);
    }
    void Secondary(object sender,EventArgs e) {
        if(stage==2) Process.Start("explorer.exe","\""+installed+"\"");
        else Close();
    }
    void Extract(string target,bool includeSource) {
        long copied=0, last=0;
        using (var zip=Archive("app.zip")) {
            foreach(var entry in zip.Entries) {
                int slash=entry.FullName.IndexOf('/');
                if(slash<0 || entry.Name.Length==0) continue;
                string file=Path.GetFullPath(Path.Combine(target,entry.FullName.Substring(slash+1)));
                if(!file.StartsWith(target+"\\",StringComparison.OrdinalIgnoreCase)) throw new IOException("Invalid package path.");
                Directory.CreateDirectory(Path.GetDirectoryName(file));
                entry.ExtractToFile(file);
                copied+=entry.Length;
                if(copied-last>1024*1024) {
                    last=copied;
                    double progress=(double)copied/size;
                    Invoke(new Action(delegate { fraction=Math.Min(0.99,progress); Invalidate(); }));
                }
            }
        }
        if(!File.Exists(Path.Combine(target,"HelixSeed.exe"))) throw new IOException("Missing HelixSeed.exe");
        if(includeSource) {
            using(var src=Assembly.GetExecutingAssembly().GetManifestResourceStream("source.zip"))
            using(var dst=File.Create(Path.Combine(target,"HelixSeed-"+version+"-source.zip"))) src.CopyTo(dst);
        }
    }
    void Shortcut(Environment.SpecialFolder folder) {
        try {
            string link=Path.Combine(Environment.GetFolderPath(folder),"HelixSeed.lnk");
            dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
            dynamic shortcut=shell.CreateShortcut(link);
            shortcut.TargetPath=Path.Combine(installed,"HelixSeed.exe");
            shortcut.WorkingDirectory=installed;
            shortcut.Save();
            Log("Created "+link);
        } catch(Exception error) {
            Log("Shortcut failed. "+error.Message);
            MessageBox.Show(this,error.Message,"Could not create shortcut");
        }
    }
    void ShowStage(int value) {
        stage=value;
        foreach(Control item in new Control[]{path,browse,desktop,menu,source}) item.Visible=value==0;
        primary.Visible=secondary.Visible=value!=1;
        primary.Text=value==2?"Launch":"Install";
        secondary.Text=value==2?"Open folder":"Cancel";
        Invalidate();
    }
    async void Primary(object sender,EventArgs e) {
        if(busy) return;
        if(stage==2) {
            try {
                Process.Start(new ProcessStartInfo(Path.Combine(installed,"HelixSeed.exe")) {WorkingDirectory=installed});
                Close();
            } catch(Exception error) { MessageBox.Show(this,error.Message,"Launch failed"); }
            return;
        }
        string temp=null;
        try {
            string input=path.Text.Trim();
            if(!Path.IsPathRooted(input)) throw new IOException("Choose a full folder path.");
            installed=Path.GetFullPath(input).TrimEnd('\\');
            if(Directory.Exists(installed) && Directory.EnumerateFileSystemEntries(installed).Any()) {
                throw new IOException("This folder already contains files. Choose a new folder to keep your existing installation.");
            }
            bool includeSource=source.Checked;
            busy=true;
            fraction=0;
            status="Copying application files";
            ShowStage(1);
            Log("Installing to "+installed);
            temp=installed+".setup-"+Guid.NewGuid().ToString("N");
            Directory.CreateDirectory(temp);
            await Task.Run(delegate { Extract(temp,includeSource); });
            if(Directory.Exists(installed)) Directory.Delete(installed,false);
            Directory.Move(temp,installed);
            temp=null;
            fraction=1;
            if(desktop.Checked) Shortcut(Environment.SpecialFolder.DesktopDirectory);
            if(menu.Checked) Shortcut(Environment.SpecialFolder.Programs);
            Log("Installation complete.");
            ShowStage(2);
        } catch(Exception error) {
            Log(error.Message);
            ShowStage(0);
            MessageBox.Show(this,error.Message,"Installation failed");
        } finally {
            busy=false;
            if(temp!=null && Directory.Exists(temp)) {
                try { Directory.Delete(temp,true); } catch(Exception error) { Log(error.Message); }
            }
        }
    }
}
}
