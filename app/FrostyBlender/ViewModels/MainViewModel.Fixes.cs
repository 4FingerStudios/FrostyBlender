using System;
using System.IO;
using System.Text.Json.Nodes;
using System.Threading.Tasks;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using FrostyBlender.Services;

namespace FrostyBlender.ViewModels;

/// <summary>Small fixes between releases (patch.py publishes them, frostbite_importer/addon_patch.py installs them).</summary>
public partial class MainViewModel
{
    private JsonObject? _fix;
    private string? _fixCheckedFor;
    private int _installedFix = -1;
    private bool _fixRestart;
    [ObservableProperty] private string _fixStatus = "Small fixes for your add-on version are checked when Blender connects.";
    [ObservableProperty] private bool _fixAvailable;
    [ObservableProperty] private bool _fixBusy;

    /// <summary>Called on every ping: checks GitHub once per add-on version Blender reports.</summary>
    private void RefreshFixes(JsonObject? ping, string running)
    {
        if (ping?["addon_patch"] is not JsonValue level) return;  // Blender closed, or an add-on without fixes support
        _installedFix = level.GetValue<int>();
        _fixRestart = ping["patch_restart"]?.GetValue<bool>() == true;
        if (UnrealEnabled || FixBusy || string.IsNullOrEmpty(running)) return;
        if (_fixCheckedFor == running) { RefreshFixStatus(); return; }
        _fixCheckedFor = running;
        _ = CheckForFixes(CheckUpdatesOnStartup);
    }

    private void RefreshFixStatus()
    {
        var latest = _fix?["patch"]?.GetValue<int>() ?? 0;
        FixAvailable = latest > _installedFix && _installedFix >= 0;
        var notes = _fix?["notes"]?.GetValue<string>() ?? "";
        FixStatus = FixAvailable ? $"Fix {latest} for add-on {_runningAddonVersion} is available: {notes}"
            : _fixRestart ? $"Fix {_installedFix} installed. Restart Blender to finish it ({notes})."
            : _installedFix > 0 ? $"Add-on {_runningAddonVersion} has every fix (fix {_installedFix}: {notes})."
            : $"No fixes for add-on {_runningAddonVersion} yet.";
    }

    [RelayCommand]
    private async Task CheckForFixes() => await CheckForFixes(false);

    private async Task CheckForFixes(bool install)
    {
        if (FixBusy || string.IsNullOrEmpty(_runningAddonVersion)) return;
        FixBusy = true;
        try
        {
            FixStatus = "Checking GitHub for fixes...";
            _fix = await _updater.CheckPatchAsync(_runningAddonVersion);
            RefreshFixStatus();
        }
        catch (Exception error) { FixStatus = "Could not check for fixes: " + error.Message; }
        finally { FixBusy = false; }
        // Fixes are small and checked twice, so the startup check installs them unasked (when Blender is idle).
        if (install && FixAvailable && !Sending && _job == null) await InstallFixes();
    }

    [RelayCommand]
    private async Task InstallFixes()
    {
        if (FixBusy || AddonUpdateBusy || _fix == null || !FixAvailable) return;
        FixBusy = true;
        var folder = Path.Combine(BlenderLink.Folder, "updates", "fix-" + Guid.NewGuid().ToString("N"));
        try
        {
            if (Sending || _job != null) throw new InvalidOperationException("Wait for the current import to finish.");
            if (_addonRestartVersion != null) throw new InvalidOperationException("Restart Blender to finish the add-on update first.");
            Directory.CreateDirectory(folder);
            await _updater.DownloadPatchAsync(_fix, folder,
                new Progress<int>(percent => FixStatus = $"Downloading fix... {percent}%"));
            FixStatus = "Waiting for Blender to install the fix...";
            var job = await _link.PatchAddon(new JsonObject { ["manifest"] = _fix.DeepClone(), ["folder"] = folder });
            var deadline = DateTime.UtcNow.AddMinutes(2);
            while (DateTime.UtcNow < deadline)
            {
                await Task.Delay(500);
                var result = (await _link.Get("/status"))?["jobs"]?[job];
                var state = result?["state"]?.GetValue<string>();
                if (state is not ("done" or "failed")) continue;
                if (state == "failed") throw new InvalidOperationException(result?["message"]?.GetValue<string>() ?? "Blender rejected the fix.");
                var ping = await _link.Get("/ping");
                _installedFix = ping?["addon_patch"]?.GetValue<int>() ?? _fix["patch"]!.GetValue<int>();
                _fixRestart = ping?["patch_restart"]?.GetValue<bool>() == true;
                RefreshFixStatus();
                return;
            }
            throw new TimeoutException("Blender has not confirmed the fix yet. Keep Blender open and try again.");
        }
        catch (Exception error) { FixStatus = "Could not install the fix: " + error.Message; }
        finally
        {
            FixBusy = false;
            try { Directory.Delete(folder, true); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }
}
