using System;
using System.Diagnostics;
using System.IO;
using System.Text.Json.Nodes;
using System.Threading.Tasks;

namespace FrostyBlender.Services;

/// <summary>Lists a game's maps, characters, NPCs, props, effects and animations by running the add-on's own
/// discover tools on Blender's Python (so Blender does not need to be open). Results are cached per
/// game and add-on version; a refresh scans again.</summary>
public sealed class Discovery
{
    private readonly BlenderLink _link;

    public Discovery(BlenderLink link) => _link = link;

    public static string BridgeAction(Section section) => section switch
    {
        Section.Maps => "discover",
        Section.Characters => "cosmetics-discover",
        Section.Npcs => "npcs-discover",
        Section.Props => "props-discover",
        Section.Effects => "effects-discover",
        Section.Explorer => "explorer-list",
        Section.Animations => "animations-discover",
        _ => throw new ArgumentOutOfRangeException(nameof(section)),
    };

    // The game folder is part of the name: two installs of one game (Steam and a console build, say) keep
    // separate lists, and pointing the add-on at another folder never shows the old folder's list.
    private string CacheFile(Section section, string game, string folder) =>
        Path.Combine(BlenderLink.Folder, "cache", $"{game}_{section}_{_link.Info?.AddonVersion}_{FolderKey(folder)}.json".ToLowerInvariant());

    private static string FolderKey(string folder) =>
        Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(
            System.Text.Encoding.UTF8.GetBytes(Path.GetFullPath(folder).TrimEnd('\\', '/').ToLowerInvariant())))[..8];

    public async Task<JsonObject> Scan(Section section, string game, bool refresh)
    {
        var info = _link.Info ?? throw new InvalidOperationException(
            "Open Blender once with the FrostyBlender add-on installed, then click Retry.");
        var folder = info.GameFolder(game);
        if (string.IsNullOrEmpty(folder) || !Directory.Exists(folder))
            throw new InvalidOperationException(
                $"The {game} folder isn't set. Set it in Blender: Edit > Preferences > Add-ons > Frostbite Map Importer.");
        var cache = CacheFile(section, game, folder);
        if (!refresh && File.Exists(cache))
        {
            try { return JsonNode.Parse(await File.ReadAllTextAsync(cache))!.AsObject(); }
            catch (Exception) { /* scan again */ }
        }
        Directory.CreateDirectory(Path.GetDirectoryName(cache)!);
        var output = Path.Combine(Path.GetTempPath(), $"frostyblender_{Guid.NewGuid():N}.json");
        var start = new ProcessStartInfo(info.Python)
        {
            CreateNoWindow = true,
            UseShellExecute = false,
            RedirectStandardError = true,
            RedirectStandardOutput = true,
        };
        foreach (var arg in new[] { info.Bridge, BridgeAction(section), "--tools", info.Tools, "--game", folder, "--out", output })
            start.ArgumentList.Add(arg);
        using var process = Process.Start(start) ?? throw new InvalidOperationException("Couldn't start Blender's Python");
        var stderr = process.StandardError.ReadToEndAsync();
        _ = process.StandardOutput.ReadToEndAsync();
        await process.WaitForExitAsync();
        JsonObject result;
        try
        {
            result = JsonNode.Parse(await File.ReadAllTextAsync(output))!.AsObject();
        }
        catch (Exception)
        {
            var lines = (await stderr).Trim().Split('\n');
            throw new InvalidOperationException("Scan failed: " + (lines.Length > 0 ? lines[^1].Trim() : "no output"));
        }
        finally
        {
            try { File.Delete(output); } catch (IOException) { }
        }
        if (result["ok"]?.GetValue<bool>() != true)
            throw new InvalidOperationException("Scan failed: " + (result["error"]?.GetValue<string>() ?? "unknown error"));
        await File.WriteAllTextAsync(cache, result.ToJsonString());
        return result;
    }

    /// <summary>Runs one bridge action that writes its answer to --out (no caching), e.g. the explorer's
    /// inspect and export. `extra` are further arguments in pairs.</summary>
    public async Task<JsonObject> Run(string action, string game, params string[] extra)
    {
        var info = _link.Info ?? throw new InvalidOperationException(
            "Open Blender once with the FrostyBlender add-on installed, then try again.");
        var folder = info.GameFolder(game);
        if (string.IsNullOrEmpty(folder) || !Directory.Exists(folder))
            throw new InvalidOperationException($"The {game} folder isn't set in the add-on's preferences.");
        var output = Path.Combine(Path.GetTempPath(), $"frostyblender_{Guid.NewGuid():N}.json");
        var start = new ProcessStartInfo(info.Python)
        {
            CreateNoWindow = true, UseShellExecute = false, RedirectStandardError = true, RedirectStandardOutput = true,
        };
        foreach (var arg in new[] { info.Bridge, action, "--tools", info.Tools, "--game", folder, "--reader", info.Reader, "--out", output })
            start.ArgumentList.Add(arg);
        foreach (var arg in extra) start.ArgumentList.Add(arg);
        using var process = Process.Start(start) ?? throw new InvalidOperationException("Couldn't start Blender's Python");
        var stderr = process.StandardError.ReadToEndAsync();
        _ = process.StandardOutput.ReadToEndAsync();
        await process.WaitForExitAsync();
        try
        {
            var result = JsonNode.Parse(await File.ReadAllTextAsync(output))!.AsObject();
            if (result["ok"]?.GetValue<bool>() != true)
                throw new InvalidOperationException(result["error"]?.GetValue<string>() ?? "unknown error");
            return result;
        }
        catch (IOException)
        {
            var lines = (await stderr).Trim().Split(Environment.NewLine);
            throw new InvalidOperationException(lines.Length > 0 ? lines[^1].Trim() : "no output");
        }
        finally
        {
            try { File.Delete(output); } catch (IOException) { }
        }
    }
}

public enum Section { Maps, Characters, Npcs, Props, Effects, Animations, Explorer, Plugins, Settings }
