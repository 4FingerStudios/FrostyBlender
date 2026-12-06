using System;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text.RegularExpressions;

namespace FrostyBlender.Services;

/// <summary>Installs plugin zips into %LOCALAPPDATA%/FrostyBlender/plugins (loaded by frostbite_importer/plugins.py).</summary>
public static class PluginInstaller
{
    public static readonly Regex Id = new("^[a-z0-9][a-z0-9_-]{0,47}$", RegexOptions.CultureInvariant);

    /// <summary>Unpacks a plugin zip (plugin.json and plugin.py at its root, or in one folder) into plugins/&lt;id&gt;.
    /// An installed plugin with the same id is replaced and keeps its on/off state.</summary>
    public static string Install(string zip, string pluginsFolder)
    {
        using var archive = ZipFile.OpenRead(zip);
        var entries = archive.Entries.Where(e => e.FullName.Length > 0 && !e.FullName.EndsWith('/')).ToList();
        if (entries.Count == 0 || entries.Count > 2000 || entries.Sum(e => e.Length) > 200L << 20)
            throw new InvalidDataException("The zip is empty or too large for a plugin.");
        var manifest = entries.Where(e => e.Name == "plugin.json").OrderBy(e => e.FullName.Count(c => c == '/')).FirstOrDefault()
            ?? throw new InvalidDataException("The zip has no plugin.json.");
        var root = manifest.FullName[..^"plugin.json".Length];
        if (root.Count(c => c == '/') > 1) throw new InvalidDataException("plugin.json must be at the top of the zip or in one folder.");
        if (archive.GetEntry(root + "plugin.py") == null) throw new InvalidDataException("The zip has no plugin.py next to plugin.json.");
        var raw = (root.Length > 0 ? root.TrimEnd('/') : Path.GetFileNameWithoutExtension(zip)).ToLowerInvariant();
        var id = Regex.Replace(raw, "[^a-z0-9_-]+", "_").Trim('_', '-');
        if (id.Length > 48) id = id[..48];
        if (!Id.IsMatch(id)) throw new InvalidDataException("Could not make a folder name for this plugin.");
        Directory.CreateDirectory(pluginsFolder);
        var stage = Path.Combine(pluginsFolder, ".install-" + Guid.NewGuid().ToString("N"));
        var stageFull = Path.GetFullPath(stage) + Path.DirectorySeparatorChar;
        try
        {
            foreach (var entry in entries.Where(e => e.FullName.StartsWith(root, StringComparison.Ordinal)))
            {
                var relative = entry.FullName[root.Length..];
                var target = Path.GetFullPath(Path.Combine(stage, relative));
                if (!target.StartsWith(stageFull, StringComparison.OrdinalIgnoreCase) || relative.Contains('\\') || relative.Contains(':'))
                    throw new InvalidDataException("Unsafe path in the zip: " + entry.FullName);
                Directory.CreateDirectory(Path.GetDirectoryName(target)!);
                entry.ExtractToFile(target);
            }
            var dest = Path.Combine(pluginsFolder, id);
            if (Directory.Exists(dest)) Directory.Delete(dest, true);
            Directory.Move(stage, dest);
        }
        finally
        {
            if (Directory.Exists(stage)) Directory.Delete(stage, true);
        }
        return id;
    }
}
