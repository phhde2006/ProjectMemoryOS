using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Windows.Forms;

internal enum LaunchChoice { None, Retry, Classic, Diagnostics, Close }

// 启动页只在状态切换时更新文字，背景与品牌始终使用同一份静态图。
internal sealed class Splash : Form {
    readonly bool classic;
    readonly StatusLine status;
    readonly Panel card;
    readonly Label heading, detail;
    readonly Button retry, diagnostics;
    bool slow, diagnosing;
    LaunchChoice choice;
    Bitmap frame;
    const int W = 640, H = 360;
    [DllImport("user32.dll")] static extern IntPtr MonitorFromPoint(Point pt, uint flags);
    [DllImport("shcore.dll")] static extern int GetDpiForMonitor(IntPtr monitor, int kind, out uint x, out uint y);

    // Windows 10/11 的不同屏幕可独立缩放，按实际显示启动页的屏幕计算物理像素。
    static float ScaleAt(Point point) {
        uint x, y;
        if (GetDpiForMonitor(MonitorFromPoint(point, 2), 0, out x, out y) == 0 && x > 0)
            return x / 96f;
        using (var g = Graphics.FromHwnd(IntPtr.Zero)) return g.DpiX / 96f;
    }

    public Splash(bool useClassic) {
        classic = useClassic;
        Text = "Project Memory OS · 启动";
        AutoScaleMode = AutoScaleMode.None;
        FormBorderStyle = FormBorderStyle.None;
        ShowInTaskbar = false;
        StartPosition = FormStartPosition.Manual;
        BackColor = Color.FromArgb(3,6,14);
        DoubleBuffered = true;
        KeyPreview = true;
        Point pointer = Cursor.Position;
        Bounds = Screen.FromPoint(pointer).Bounds;
        status = new StatusLine();
        Controls.Add(status);
        float scale = Math.Min(ScaleAt(pointer), Math.Min(Width / 340f, Height / 220f));
        Func<int,int> px = value => (int)Math.Round(value * scale);
        card = new Panel {
            Size = new Size(px(320),px(200)), BackColor = Color.FromArgb(10,18,32),
            Visible = false, TabStop = false, AccessibleName = "启动提示"
        };
        card.Paint += delegate(object sender, PaintEventArgs e) {
            using (var pen = new Pen(Color.FromArgb(26,44,72)))
                e.Graphics.DrawRectangle(pen,0,0,card.Width - 1,card.Height - 1);
        };
        Controls.Add(card);
        heading = new Label {
            Bounds = new Rectangle(px(14),px(18),px(292),px(36)), TextAlign = ContentAlignment.MiddleCenter,
            Font = new Font("Microsoft YaHei UI",20f*scale,FontStyle.Bold,GraphicsUnit.Pixel),
            ForeColor = Color.FromArgb(246,249,255)
        };
        detail = new Label {
            Bounds = new Rectangle(px(15),px(57),px(290),px(72)), TextAlign = ContentAlignment.MiddleCenter,
            Font = new Font("Microsoft YaHei UI",13f*scale,FontStyle.Regular,GraphicsUnit.Pixel),
            ForeColor = Color.FromArgb(197,215,240), UseMnemonic = false
        };
        card.Controls.Add(heading);
        card.Controls.Add(detail);
        retry = MakeButton("重试",LaunchChoice.Retry,px(14),px(70),scale,0);
        MakeButton("打开经典版",LaunchChoice.Classic,px(92),px(110),scale,1).Enabled = !classic;
        diagnostics = MakeButton("查看诊断",LaunchChoice.Diagnostics,px(210),px(96),scale,2);
        PositionControls();
        Waiting(0);
    }

    Button MakeButton(string label, LaunchChoice action, int x, int width, float scale, int index) {
        var button = new Button {
            Text = label, TabIndex = index, FlatStyle = FlatStyle.Flat, UseVisualStyleBackColor = false,
            Font = new Font("Microsoft YaHei UI",13f*scale,FontStyle.Regular,GraphicsUnit.Pixel),
            ForeColor = index == 0 ? Color.FromArgb(3,13,28) : Color.FromArgb(230,241,255),
            BackColor = index == 0 ? Color.FromArgb(120,186,255) : Color.FromArgb(16,33,57),
            Bounds = new Rectangle(x,(int)Math.Round(142*scale),width,(int)Math.Round(40*scale)),
            Cursor = Cursors.Hand
        };
        button.FlatAppearance.BorderColor = index == 0 ? Color.FromArgb(120,186,255) : Color.FromArgb(55,82,117);
        button.FlatAppearance.MouseOverBackColor = index == 0 ? Color.FromArgb(166,214,255) : Color.FromArgb(29,53,86);
        button.Click += delegate { choice = action; };
        card.Controls.Add(button);
        return button;
    }

    void PositionControls() {
        if (status == null || card == null) return;
        float scale = Math.Min(ClientSize.Width/(float)W,ClientSize.Height/(float)H);
        int lineHeight = (int)Math.Ceiling(34*scale);
        status.Bounds = new Rectangle(0,ClientSize.Height - (int)Math.Round(32*scale) - lineHeight/2,
                                      ClientSize.Width,lineHeight);
        status.ArtScale = scale;
        card.Location = new Point((ClientSize.Width-card.Width)/2,(ClientSize.Height-card.Height)/2);
    }

    protected override void OnSizeChanged(EventArgs e) {
        base.OnSizeChanged(e);
        PositionControls();
    }

    // 控件保留原生文字和辅助功能名称，让读屏器也能读取实际显示的阶段。
    sealed class StatusLine : Control {
        public float ArtScale;
        internal StatusLine() {
            SetStyle(ControlStyles.SupportsTransparentBackColor | ControlStyles.UserPaint |
                     ControlStyles.OptimizedDoubleBuffer, true);
            BackColor = Color.Transparent;
            AccessibleRole = AccessibleRole.StaticText;
            TabStop = false;
        }
        internal void UpdateCaption(string caption) {
            Text = caption;
            AccessibleName = caption;
            Invalidate();
            if (IsHandleCreated) AccessibilityNotifyClients(AccessibleEvents.NameChange,-1);
        }
        protected override void OnPaint(PaintEventArgs e) {
            if (ArtScale <= 0 || String.IsNullOrEmpty(Text)) return;
            var g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TranslateTransform((Width-W*ArtScale)/2,Height*.5f);
            g.ScaleTransform(ArtScale,ArtScale);
            using (var face = Choose("YouYuan","幼圆","Microsoft YaHei UI","Noto Sans SC"))
                Lettering(g,Text,face,14.6f,1.8f,0,Color.FromArgb(219,232,249),.30f,true);
        }
    }

    internal void Waiting(long elapsed) {
        slow = elapsed >= 6000;
        string caption = slow
            ? (classic ? "启动比平时慢，正在等待经典版响应" : "启动比平时慢，正在等待工作台响应 · 按 C 打开经典版")
            : elapsed >= 1500 ? "正在唤醒本机数据库…" : classic ? "正在打开经典界面" : "正在打开工作台";
        if (card.Visible) {
            card.Hide();
            status.Show();
            AcceptButton = null;
            Invalidate();
        }
        if (status.Text == caption) return;
        status.UpdateCaption(caption);
    }

    internal void Failure(string reason, bool diagnostic) {
        diagnosing = diagnostic;
        heading.Text = diagnostic ? "启动诊断" : classic ? "经典版没有响应" : "工作台没有响应";
        detail.Text = reason;
        diagnostics.Text = diagnostic ? "返回" : "查看诊断";
        if (!card.Visible) {
            status.Hide();
            card.Show();
            card.BringToFront();
            Invalidate();
        }
        AcceptButton = retry;
        if (!diagnostic) ActiveControl = retry;
    }
    internal bool Diagnosing { get { return diagnosing; } }
    internal LaunchChoice TakeChoice() {
        var result = choice;
        choice = LaunchChoice.None;
        return result;
    }
    protected override bool ProcessCmdKey(ref Message msg, Keys keyData) {
        if (keyData == Keys.C && !classic && (slow || card.Visible)) {
            choice = LaunchChoice.Classic;
            return true;
        }
        if (keyData == Keys.Escape && card.Visible) {
            choice = LaunchChoice.Retry;
            return true;
        }
        return base.ProcessCmdKey(ref msg,keyData);
    }
    protected override void OnFormClosing(FormClosingEventArgs e) {
        if (e.CloseReason == CloseReason.UserClosing) {
            e.Cancel = true;
            choice = LaunchChoice.Close;
        }
        base.OnFormClosing(e);
    }

    static FontFamily Choose(params string[] families) {
        foreach (string name in families) {
            try { return new FontFamily(name); } catch (ArgumentException) { }
        }
        return FontFamily.GenericSansSerif;
    }

    // 直接按矢量轮廓排版，避免小字号位图字形和缩放时的台阶。
    static void Lettering(Graphics g, string text, FontFamily face, float size, float spacing,
                          float y, Color ink, float weight, bool chinese) {
        using (var line = new GraphicsPath(FillMode.Winding))
        using (var fmt = new StringFormat(StringFormat.GenericTypographic)) {
            int style = face.IsStyleAvailable(FontStyle.Regular) ? 0 : 1;
            float x = 0;
            foreach (char ch in text) {
                if (ch == ' ') { x += size*.38f+spacing; continue; }
                using (var glyph = new GraphicsPath()) {
                    glyph.AddString(ch.ToString(),face,style,size,PointF.Empty,fmt);
                    var box = glyph.GetBounds();
                    float advance = chinese ? size : box.Width;
                    using (var m = new Matrix()) {
                        m.Translate(x+(advance-box.Width)/2-box.Left,0);
                        glyph.Transform(m);
                    }
                    line.AddPath(glyph,false);
                    x += advance+spacing;
                }
            }
            RectangleF bounds = line.GetBounds();
            using (var origin = new Matrix()) {
                origin.Translate(W*.5f-bounds.Left-bounds.Width*.5f, y-bounds.Top-bounds.Height*.5f);
                line.Transform(origin);
            }
            using (var shadow = new Pen(Color.FromArgb(58,1,8,19),weight+1.9f)) {
                shadow.LineJoin = LineJoin.Round;
                g.DrawPath(shadow,line);
            }
            if (weight > 0) {
                using (var stroke = new Pen(ink,weight)) {
                    stroke.LineJoin = LineJoin.Round;
                    g.DrawPath(stroke,line);
                }
            }
            using (var brush = new SolidBrush(ink)) g.FillPath(brush,line);
        }
    }

    // 在不同屏幕上等比铺满画面。镜像采样可避免双三次插值在画面边缘引入黑线。
    static void Backdrop(Graphics g,int width,int height) {
        g.Clear(Color.FromArgb(3,6,14));
        using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("PMOS.Space")) {
            if (stream == null) throw new InvalidDataException("启动器未包含星空背景。");
            using (var source = Image.FromStream(stream))
            using (var attributes = new ImageAttributes()) {
                float scale = Math.Max((float)width/source.Width,(float)height/source.Height);
                float w = width/scale, h = height/scale;
                attributes.SetWrapMode(WrapMode.TileFlipXY);
                g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                g.DrawImage(source,new Rectangle(0,0,width,height),(source.Width-w)*.5f,
                            (source.Height-h)*.5f,w,h,GraphicsUnit.Pixel,attributes);
            }
        }
    }

    static void PaintScene(Graphics g, int width,int height,bool legacy, bool includeStatus) {
        Backdrop(g,width,height);
        g.SmoothingMode = SmoothingMode.AntiAlias;
        float scale = Math.Min(width/(float)W,height/(float)H);
        g.TranslateTransform((width-W*scale)/2,(height-H*scale)/2);
        g.ScaleTransform(scale,scale);
        using (var zh = Choose("YouYuan","幼圆","Microsoft YaHei UI","Noto Sans SC"))
        using (var latin = Choose("Arial Rounded MT Bold","Segoe UI Semibold","Segoe UI")) {
            Lettering(g,"记忆工坊",zh,58f,10.5f,157f,Color.FromArgb(246,249,255),1.36f,true);
            Lettering(g,"PROJECT MEMORY OS",latin,11.6f,3.55f,211f,Color.FromArgb(190,216,245),0,false);
            if (includeStatus)
                Lettering(g,legacy ? "正在打开经典界面" : "正在打开工作台",
                          zh,14.6f,1.8f,328f,Color.FromArgb(219,232,249),.30f,true);
        }
    }

    // 一次生成完整画面后再显示。仅在分辨率变化时重绘，避免每次曝光都重复解码。
    internal static Bitmap Render(int width, int height, bool legacy) {
        return RenderScene(width,height,legacy,true);
    }
    static Bitmap RenderScene(int width, int height, bool legacy, bool includeStatus) {
        var bitmap = new Bitmap(width,height,PixelFormat.Format32bppPArgb);
        try {
            using (var g = Graphics.FromImage(bitmap)) PaintScene(g,width,height,legacy,includeStatus);
            return bitmap;
        } catch {
            bitmap.Dispose();
            throw;
        }
    }

    protected override void OnPaint(PaintEventArgs e) {
        if (ClientSize.Width == 0 || ClientSize.Height == 0) return;
        if (frame == null || frame.Size != ClientSize) {
            if (frame != null) frame.Dispose();
            frame = RenderScene(ClientSize.Width,ClientSize.Height,classic,false);
        }
        e.Graphics.DrawImageUnscaled(frame,0,0);
        if (card.Visible) {
            using (var dim = new SolidBrush(Color.FromArgb(153,0,0,0)))
                e.Graphics.FillRectangle(dim,ClientRectangle);
        }
    }
    protected override void Dispose(bool disposing) {
        if (disposing && frame != null) { frame.Dispose(); frame = null; }
        base.Dispose(disposing);
    }
}
