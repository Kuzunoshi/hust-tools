using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("B站下载器和音频转换器")]
[assembly: AssemblyDescription("MediaDesk · 分集下载与音频转换")]
[assembly: AssemblyProduct("HUST Tools · MediaDesk")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

internal static class MediaDesk
{
    const string Title = "B站下载器和音频转换器";
    static readonly Assembly Program = Assembly.GetExecutingAssembly();
    static string Hash(Stream source)
    {
        using (var sha = new SHA256CryptoServiceProvider())
            return BitConverter.ToString(sha.ComputeHash(source)).Replace("-", "").ToLowerInvariant();
    }
    static string HashFile(string file)
    {
        using (Stream s = File.OpenRead(file)) return Hash(s);
    }
    static void CheckFolder(string dir)
    {
        Directory.CreateDirectory(dir);
        if ((File.GetAttributes(dir) & FileAttributes.ReparsePoint) != 0)
            throw new IOException("程序缓存目录指向其他位置，无法写入。");
    }
    static Form Preparing()
    {
        Application.EnableVisualStyles();
        var form = new Form {
            Text = Title, Icon = Icon.ExtractAssociatedIcon(Program.Location),
            Font = new Font("Microsoft YaHei UI", 9), BackColor = Color.White,
            AutoScaleMode = AutoScaleMode.Dpi, FormBorderStyle = FormBorderStyle.FixedSingle,
            StartPosition = FormStartPosition.CenterScreen, ClientSize = new Size(355,92),
            ControlBox = false, MaximizeBox = false, MinimizeBox = false
        };
        form.Controls.Add(new PictureBox { Image = form.Icon.ToBitmap(), SizeMode = PictureBoxSizeMode.Zoom,
                                          Left = 19, Top = 18, Width = 35, Height = 35 });
        form.Controls.Add(new Label { Text = "正在准备运行组件，请稍候…", AutoSize = true, Left=67,Top=27,
                                      ForeColor=Color.FromArgb(26,38,73) });
        form.Controls.Add(new ProgressBar { Left=20,Top=65,Width=315,Height=6 });
        form.Show();
        form.Refresh();
        return form;
    }

    static string Deploy(string home, bool quiet)
    {
        string build;
        var manifest = new Dictionary<string,string>(StringComparer.Ordinal);
        using (Stream s=Program.GetManifestResourceStream("MediaDesk.files"))
        {
            build = Hash(s).Substring(0,16);
            s.Position=0;
            using (var r=new StreamReader(s, Encoding.UTF8))
            {
                string line;
                while ((line=r.ReadLine())!=null)
                    manifest.Add(line.Substring(65), line.Substring(0,64));
            }
        }
        string root = Path.GetFullPath(Path.Combine(home, "app-" + build));
        CheckFolder(root);
        using (var mutex=new Mutex(false, @"Local\HUST.MediaDesk.cache." + build))
        {
            try { if (!mutex.WaitOne(90000)) throw new IOException("另一个窗口正在准备应用，请稍后重试。"); }
            catch (AbandonedMutexException) { }
            Form progress = null;
            try
            {
                using (Stream source=Program.GetManifestResourceStream("MediaDesk.payload"))
                using (var archive=new ZipArchive(source,ZipArchiveMode.Read,false,Encoding.UTF8))
                {
                    if (archive.Entries.Count != manifest.Count) throw new InvalidDataException("程序资源不完整。");
                    int n=0;
                    foreach (var entry in archive.Entries)
                    {
                        string name=entry.FullName;
                        string file=Path.GetFullPath(Path.Combine(root,name.Replace('/','\\')));
                        if (!file.StartsWith(root+"\\",StringComparison.OrdinalIgnoreCase) || !manifest.ContainsKey(name))
                            throw new InvalidDataException("程序资源路径无效。");
                        n++;
                        if (File.Exists(file) && new FileInfo(file).Length==entry.Length &&
                            (File.GetAttributes(file)&FileAttributes.ReparsePoint)==0 &&
                            HashFile(file)==manifest[name]) continue;
                        if (!quiet && progress==null) progress=Preparing();
                        CheckFolder(Path.GetDirectoryName(file));
                        string tmp=file+"."+Guid.NewGuid().ToString("N")+".tmp";
                        try
                        {
                            using (Stream zipdata=entry.Open())
                            using (Stream output=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
                                zipdata.CopyTo(output);
                            if (HashFile(tmp)!=manifest[name]) throw new InvalidDataException("组件校验失败，请重新获取程序。");
                            if (File.Exists(file)) File.Replace(tmp,file,null);
                            else File.Move(tmp,file);
                        }
                        finally { if(File.Exists(tmp)) File.Delete(tmp); }
                        if (progress!=null)
                        {
                            ((ProgressBar)progress.Controls[2]).Value=n*100/archive.Entries.Count;
                            Application.DoEvents();
                        }
                    }
                }
            }
            finally
            {
                if(progress!=null) progress.Dispose();
                mutex.ReleaseMutex();
            }
        }
        return root;
    }

    [STAThread]
    private static int Main(string[] args)
    {
        bool test=args.Length==1 && args[0]=="--self-test";
        string home=null;
        try
        {
            string dir=Environment.GetEnvironmentVariable("LOCALAPPDATA");
            if (String.IsNullOrEmpty(dir) || !Path.IsPathRooted(dir))
                dir=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (String.IsNullOrEmpty(dir)) throw new IOException("找不到本地应用目录。");
            home=Path.GetFullPath(Path.Combine(dir,"HUST-Tools","MediaDesk"));
            CheckFolder(home);
            string runtime=Deploy(home,test);
            string qt=Path.Combine(runtime,@"Lib\site-packages\PyQt6\Qt6");
            var start=new ProcessStartInfo {
                FileName=Path.Combine(runtime,"pythonw.exe"), WorkingDirectory=runtime,
                UseShellExecute=false, CreateNoWindow=true,
                Arguments="-I -S -B -X utf8 MediaDesk\\启动界面.pyw" + (test ? " --self-test" : "")
            };
            start.EnvironmentVariables["PATH"]=Path.Combine(runtime,"bin")+";"+Path.Combine(qt,"bin")+";"+
                runtime+";"+Environment.SystemDirectory+";"+Environment.GetEnvironmentVariable("SystemRoot");
            start.EnvironmentVariables["QT_PLUGIN_PATH"]=Path.Combine(qt,"plugins");
            start.EnvironmentVariables["QT_QPA_PLATFORM_PLUGIN_PATH"]=Path.Combine(qt,@"plugins\platforms");
            start.EnvironmentVariables["QT_QPA_PLATFORM"]="windows";
            start.EnvironmentVariables.Remove("PYTHONHOME");
            start.EnvironmentVariables.Remove("PYTHONPATH");
            start.EnvironmentVariables.Remove("IMAGEIO_FFMPEG_EXE");
            using(var child=Process.Start(start))
            {
                if(test) { child.WaitForExit(); return child.ExitCode; }
                if (child.WaitForExit(2200) && child.ExitCode != 0)
                    throw new IOException("运行组件未能启动，请检查系统环境和目录权限。");
            }
            return 0;
        }
        catch(Exception e)
        {
            if(test) {
                try { File.WriteAllText(Path.Combine(home,"self-test.txt"),e.ToString()); }
                catch (Exception) {}
            }
            else MessageBox.Show("未能启动应用。\n"+e.Message,Title,MessageBoxButtons.OK,MessageBoxIcon.Error);
            return 1;
        }
    }
}
