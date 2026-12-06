using System;
using System.Net.Http;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls.ApplicationLifetimes;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using FrostyBlender.Services;

namespace FrostyBlender.ViewModels;

/// <summary>Counts finished imports and exports on this PC and, when the player opts in, reports the total to the
/// Discord leaderboard (Services/Leaderboard.cs).</summary>
public partial class MainViewModel
{
    private static readonly HttpClient LeaderboardHttp = new();
    private bool _reportQueued;
    [ObservableProperty] private bool _countExports;
    [ObservableProperty] private string _leaderboardStatus = "";
    public bool LeaderboardReady => Leaderboard.Ready;
    public bool LeaderboardCanJoin => Leaderboard.Ready && SignedIn;
    public bool LeaderboardNeedsSignIn => Leaderboard.Ready && !SignedIn;
    public long ExportCount => _settings.ExportCount;
    public string ExportCountText => $"{_settings.ExportCount:N0} export{(_settings.ExportCount == 1 ? "" : "s")} on this PC";
    public string LinkCommand => _settings.LeaderboardCode is { Length: > 0 } code ? "/link code:" + Leaderboard.Pretty(code) : "";

    private void InitializeLeaderboard()
    {
#pragma warning disable MVVMTK0034 // set the field: loading the setting must not run OnCountExportsChanged
        _countExports = _settings.CountExports;
#pragma warning restore MVVMTK0034
        if (CountExports) QueueReport(TimeSpan.FromSeconds(10));
    }

    partial void OnCountExportsChanged(bool value)
    {
        if (value && string.IsNullOrEmpty(_settings.LeaderboardCode)) _settings.LeaderboardCode = Leaderboard.NewCode();
        _settings.CountExports = value;
        _settings.Save();
        OnPropertyChanged(nameof(LinkCommand));
        LeaderboardStatus = value
            ? "Now run the command below in the FrostyBlender Discord server (only you see the reply). Your total goes up within a minute of each export."
            : "Your exports aren't counted on the leaderboard any more. Run /unlink in the server to take your name off it.";
        if (value) QueueReport(TimeSpan.FromSeconds(2));
    }

    /// <summary>Call once per finished import or export.</summary>
    private void CountExport()
    {
        _settings.ExportCount++;
        _settings.Save();
        OnPropertyChanged(nameof(ExportCount));
        OnPropertyChanged(nameof(ExportCountText));
        if (CountExports) QueueReport(TimeSpan.FromSeconds(30));  // several exports in a row become one post
    }

    private async void QueueReport(TimeSpan delay)
    {
        if (_reportQueued) return;
        _reportQueued = true;
        try
        {
            await Task.Delay(delay);
            await Report();
        }
        finally { _reportQueued = false; }
    }

    private async Task Report()
    {
        if (!CountExports || !Leaderboard.Ready || DiscordUser is not { Id.Length: > 0 } user) return;
        var total = _settings.ExportCount;
        var code = _settings.LeaderboardCode ?? "";
        if (code.Length == 0 || (total == _settings.ReportedCount && user.Id == _settings.ReportedFor)) return;
        try
        {
            await Leaderboard.Send(LeaderboardHttp, Leaderboard.Post(user.Id, total, DateTimeOffset.UtcNow.ToUnixTimeSeconds(), code));
            _settings.ReportedCount = total;
            _settings.ReportedFor = user.Id;
            _settings.Save();
        }
        catch (Exception error) when (error is HttpRequestException or TaskCanceledException or InvalidOperationException)
        {
            LeaderboardStatus = "Couldn't reach Discord to update the leaderboard; it tries again after your next export.";
        }
    }

    [RelayCommand]
    private async Task CopyLinkCommand()
    {
        var window = (Application.Current?.ApplicationLifetime as IClassicDesktopStyleApplicationLifetime)?.MainWindow;
        if (window?.Clipboard == null || LinkCommand.Length == 0) return;
        await window.Clipboard.SetTextAsync(LinkCommand);
        LeaderboardStatus = "Copied. Paste it into any channel of the FrostyBlender server and press Enter.";
    }

    [RelayCommand]
    private void NewLinkCode()
    {
        _settings.LeaderboardCode = Leaderboard.NewCode();
        _settings.ReportedCount = -1;
        _settings.Save();
        OnPropertyChanged(nameof(LinkCommand));
        LeaderboardStatus = "New code made. Run /link with it again; the old code stops working.";
    }
}
