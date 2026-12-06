using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls.ApplicationLifetimes;
using Avalonia.Platform.Storage;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using FrostyBlender.Services;

namespace FrostyBlender.ViewModels;

/// <summary>One installed plugin (a folder in %LOCALAPPDATA%/FrostyBlender/plugins).</summary>
public partial class PluginRow : ObservableObject
{
    private readonly Action<PluginRow> _changed;
    public PluginRow(string id, JsonObject? manifest, Action<PluginRow> changed)
    {
        _changed = changed;
        Id = id;
        Name = Str(manifest, "name") is { Length: > 0 } name ? name : id;
        Version = Str(manifest, "version");
        Author = Str(manifest, "author");
        Description = Str(manifest, "description");
    }

    public string Id { get; }
    public string Name { get; }
    public string Version { get; }
    public string Author { get; }
    public string Description { get; }
    public string Byline => string.Join(" · ", new[] { Version.Length > 0 ? "v" + Version : "", Author.Length > 0 ? "by " + Author : "" }.Where(s => s.Length > 0));
    [ObservableProperty] private bool _enabled;
    [ObservableProperty] private string _state = "";
    public bool Loading { get; set; }

    partial void OnEnabledChanged(bool value)
    {
        if (!Loading) _changed(this);
    }

    private static string Str(JsonObject? o, string key)
    {
        try { return o?[key]?.GetValue<string>()?.Trim() ?? ""; }
        catch (InvalidOperationException) { return ""; }
    }
}

public partial class MainViewModel
{
    private static Regex PluginId => PluginInstaller.Id;
    public static string PluginsFolder => Path.Combine(BlenderLink.Folder, "plugins");
    public ObservableCollection<PluginRow> Plugins { get; } = new();
    [ObservableProperty] private string _pluginStatus = "";
    public bool NoPlugins => Plugins.Count == 0;

    [RelayCommand]
    private void RefreshPlugins()
    {
        Plugins.Clear();
        var enabled = ReadEnabled();
        var status = ReadJson(Path.Combine(PluginsFolder, "status.json"));
        if (Directory.Exists(PluginsFolder))
        {
            foreach (var dir in Directory.GetDirectories(PluginsFolder).OrderBy(d => d, StringComparer.OrdinalIgnoreCase))
            {
                var id = Path.GetFileName(dir);
                if (!PluginId.IsMatch(id) || !File.Exists(Path.Combine(dir, "plugin.py"))) continue;
                var row = new PluginRow(id, ReadJson(Path.Combine(dir, "plugin.json")) as JsonObject, SavePluginStates) { Loading = true };
                row.Enabled = enabled.Contains(id);
                row.State = PluginState(row, status?[id] as JsonObject);
                row.Loading = false;
                Plugins.Add(row);
            }
        }
        OnPropertyChanged(nameof(NoPlugins));
    }

    private string PluginState(PluginRow row, JsonObject? loaded)
    {
        if (!row.Enabled) return "Off";
        if (!Connected) return "On: loads when Blender is open";
        if (loaded == null) return "On: Blender is loading it…";
        var error = loaded["error"]?.GetValue<string>() ?? "";
        return error.Length > 0 ? "Error: " + error : "Running in Blender";
    }

    private static HashSet<string> ReadEnabled()
    {
        var list = ReadJson(Path.Combine(PluginsFolder, "enabled.json"), array: true) as JsonArray;
        return list?.Select(n => n?.GetValue<string>() ?? "").Where(id => PluginId.IsMatch(id)).ToHashSet() ?? new HashSet<string>();
    }

    private static JsonNode? ReadJson(string path, bool array = false)
    {
        try { return File.Exists(path) ? JsonNode.Parse(File.ReadAllText(path)) : null; }
        catch (Exception e) when (e is IOException or JsonException or UnauthorizedAccessException) { return null; }
    }

    private void SavePluginStates(PluginRow changed)
    {
        try
        {
            Directory.CreateDirectory(PluginsFolder);
            var on = new JsonArray(Plugins.Where(p => p.Enabled).Select(p => (JsonNode)JsonValue.Create(p.Id)!).ToArray());
            File.WriteAllText(Path.Combine(PluginsFolder, "enabled.json"), on.ToJsonString());
            PluginStatus = Connected ? "Saved. Blender reloads plugins within a second." : "Saved. Plugins load when Blender opens.";
            _ = RefreshPluginsSoon();
        }
        catch (Exception e) { PluginStatus = "Could not save: " + e.Message; }
    }

    private async Task RefreshPluginsSoon()
    {
        await Task.Delay(1500);  // let Blender reload and write status.json
        if (IsPlugins) RefreshPlugins();
    }

    [RelayCommand]
    private async Task InstallPlugin()
    {
        var window = (Application.Current?.ApplicationLifetime as IClassicDesktopStyleApplicationLifetime)?.MainWindow;
        if (window == null) return;
        var files = await window.StorageProvider.OpenFilePickerAsync(new FilePickerOpenOptions
        {
            Title = "Install a FrostyBlender plugin",
            AllowMultiple = false,
            FileTypeFilter = new[] { new FilePickerFileType("Plugin (.zip)") { Patterns = new[] { "*.zip" } } },
        });
        if (files.Count == 0 || files[0].TryGetLocalPath() is not { } zip) return;
        try
        {
            var id = PluginInstaller.Install(zip, PluginsFolder);
            RefreshPlugins();
            PluginStatus = $"Installed {Plugins.FirstOrDefault(p => p.Id == id)?.Name ?? id}. Switch it on to load it in Blender.";
        }
        catch (Exception e) when (e is IOException or InvalidDataException or UnauthorizedAccessException)
        {
            PluginStatus = "Could not install: " + e.Message;
        }
    }

    [RelayCommand]
    private void RemovePlugin(PluginRow row)
    {
        try
        {
            row.Loading = true;
            row.Enabled = false;
            Plugins.Remove(row);
            SavePluginStates(row);
            Directory.Delete(Path.Combine(PluginsFolder, row.Id), true);
            PluginStatus = $"Removed {row.Name}.";
            OnPropertyChanged(nameof(NoPlugins));
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { PluginStatus = "Could not remove: " + e.Message; }
    }

    [RelayCommand]
    private void OpenPluginsFolder()
    {
        Directory.CreateDirectory(PluginsFolder);
        Open(PluginsFolder);
    }
}
