using System;
using System.Collections.Generic;
using System.Linq;
using CommunityToolkit.Mvvm.Input;

namespace FrostyBlender.ViewModels;

/// <summary>A character's default look (costume, head, weapon...), ticked for you when you open it.</summary>
public partial class MainViewModel
{
    private readonly HashSet<Entry> _lookApplied = new();

    /// <summary>Tick a character's default look the first time it is opened, when nothing is ticked yet.</summary>
    public bool AutoDefaultLook
    {
        get => _settings.AutoDefaultLook;
        set
        {
            if (_settings.AutoDefaultLook == value) return;
            _settings.AutoDefaultLook = value;
            _settings.Save();
            OnPropertyChanged();
            if (value && SelectedEntry is { } entry && TickDefaultLook(entry, onlyIfEmpty: true)) BuildRows();
        }
    }

    /// <summary>Whether discovery found a default look for the open character.</summary>
    public bool HasDefaultLook => DefaultBundles(SelectedEntry).Count > 0;

    private static HashSet<string> DefaultBundles(Entry? entry)
    {
        var set = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        if (entry?.Node?["default"] is System.Text.Json.Nodes.JsonArray bundles)
            foreach (var bundle in bundles)
                if (bundle?.GetValue<string>() is { Length: > 0 } text) set.Add(text);
        return set;
    }

    /// <summary>Tick the entry's default look; false when there is none, or something was already ticked and
    /// <paramref name="onlyIfEmpty"/> is set.</summary>
    private bool TickDefaultLook(Entry entry, bool onlyIfEmpty)
    {
        var bundles = DefaultBundles(entry);
        if (bundles.Count == 0 || (onlyIfEmpty && entry.Items.Any(i => i.Selected))) return false;
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var item in entry.Items)
        {
            var bundle = item.Node?["bundle"]?.GetValue<string>() ?? "";
            // The same piece can be listed twice (two unlocks of one mesh): tick it once.
            item.Selected = bundles.Contains(bundle) && seen.Add(bundle);
        }
        return true;
    }

    /// <summary>Called as a character is opened: its default look, once, if the setting is on.</summary>
    private void ApplyDefaultLook(Entry? entry)
    {
        OnPropertyChanged(nameof(HasDefaultLook));
        if (entry == null || !AutoDefaultLook || !IsCharacterLike || !_lookApplied.Add(entry)) return;
        TickDefaultLook(entry, onlyIfEmpty: true);
    }

    /// <summary>Replace the ticks with the open character's default look.</summary>
    [RelayCommand]
    private void DefaultLook()
    {
        if (SelectedEntry is { } entry && TickDefaultLook(entry, onlyIfEmpty: false)) BuildRows();
    }
}
