using System;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;

namespace FrostyBlender.Services;

/// <summary>The Discord export leaderboard (opt-in). The app never talks to a server of ours: it posts the player's
/// running total into a hidden channel through a Discord webhook, and the community bot reads, checks and deletes it.
///
/// Each post is "FBX1 &lt;discord id&gt; &lt;total&gt; &lt;unix seconds&gt; &lt;signature&gt;", signed with HMAC-SHA256 under the player's
/// link code. The player gives the bot that code once with /link (an ephemeral reply only they see), so a post for
/// someone else's id, an old post sent again or a changed number fails the bot's check.</summary>
public static class Leaderboard
{
    /// <summary>The webhook of the server's hidden counts channel. Empty: the leaderboard isn't set up in this build.</summary>
    public const string Webhook = "https://discord.com/api/webhooks/1579036529810997369/-4yWfhHldxGswDKXCb3bIq1lNAtY9980S-KKkLaL6dUYDoevDgML6UZVIYmzOSglQyV5";
    private const string Alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";  // no 0/O or 1/I to misread

    public static string Url => Environment.GetEnvironmentVariable("FROSTYBLENDER_LEADERBOARD_WEBHOOK") is { Length: > 0 } url ? url : Webhook;

    public static bool Ready => Uri.TryCreate(Url, UriKind.Absolute, out var uri) && uri.Scheme == "https" &&
                                uri.Host is "discord.com" or "discordapp.com" && uri.AbsolutePath.StartsWith("/api/webhooks/", StringComparison.Ordinal);

    /// <summary>A new link code: 20 characters (100 bits).</summary>
    public static string NewCode()
    {
        var bytes = RandomNumberGenerator.GetBytes(20);
        var chars = new char[20];
        for (var i = 0; i < chars.Length; i++) chars[i] = Alphabet[bytes[i] % Alphabet.Length];
        return new string(chars);
    }

    /// <summary>ABCD-EFGH-... for reading; the bot ignores dashes, spaces and case.</summary>
    public static string Pretty(string code) => string.Join("-", Chunks(code));

    private static System.Collections.Generic.IEnumerable<string> Chunks(string code)
    {
        for (var i = 0; i < code.Length; i += 4) yield return code.Substring(i, Math.Min(4, code.Length - i));
    }

    public static string Post(string discordId, long total, long unixSeconds, string code)
    {
        using var hmac = new HMACSHA256(Encoding.UTF8.GetBytes(code.ToUpperInvariant()));
        var signature = Convert.ToHexString(hmac.ComputeHash(Encoding.UTF8.GetBytes($"{discordId}|{total}|{unixSeconds}"))).ToLowerInvariant();
        return $"FBX1 {discordId} {total} {unixSeconds} {signature}";
    }

    public static async Task Send(HttpClient http, string content, CancellationToken token = default)
    {
        if (!Ready) throw new InvalidOperationException("The leaderboard isn't set up in this build.");
        var body = new JsonObject
        {
            ["content"] = content,
            ["username"] = "FrostyBlender",
            ["allowed_mentions"] = new JsonObject { ["parse"] = new JsonArray() },
        };
        using var request = new HttpRequestMessage(HttpMethod.Post, Url)
        {
            Content = new StringContent(body.ToJsonString(), Encoding.UTF8, "application/json"),
        };
        request.Headers.UserAgent.ParseAdd("FrostyBlender-Leaderboard/1.0");
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token);
        timeout.CancelAfter(TimeSpan.FromSeconds(20));
        using var response = await http.SendAsync(request, timeout.Token);
        response.EnsureSuccessStatusCode();
    }
}
