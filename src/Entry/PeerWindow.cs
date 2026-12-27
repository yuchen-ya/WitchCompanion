using System;
using System.IO;
using System.Runtime.InteropServices;
using UnityEngine;

namespace WitchCompanion;

// Only attached to isolated AI clients. Preserve the Unity render loop and the audio clock.
internal sealed class PeerWindow : MonoBehaviour
{
    private const int Hide = 0;
    private const int ShowWithoutActivation = 4;
    private string showMarker = null!;
    private string? quitMarker;
    private float nextCheck;

    internal void Initialize(string directory, string? hostQuitMarker)
    {
        showMarker = Path.Combine(directory, "companion.show");
        quitMarker = hostQuitMarker;
        AudioListener.volume = 0f;
        UpdateVisibility();
    }

    private void LateUpdate()
    {
        // SettingTable reapplies the saved volume during startup and settings changes.
        if (AudioListener.volume != 0f) AudioListener.volume = 0f;
        if (Time.realtimeSinceStartup >= nextCheck) UpdateVisibility();
    }

    private void UpdateVisibility()
    {
        nextCheck = Time.realtimeSinceStartup + 0.5f;
        if (quitMarker != null && File.Exists(quitMarker))
        {
            Application.Quit();
            return;
        }
        bool show = File.Exists(showMarker);
        // A hidden window has no Process.MainWindowHandle. Match even after a display-mode change.
        IntPtr window = IntPtr.Zero;
        while ((window = FindWindowEx(IntPtr.Zero, window, "UnityWndClass", null)) != IntPtr.Zero)
        {
            GetWindowThreadProcessId(window, out uint pid);
            if (pid != GetCurrentProcessId()) continue;
            if (IsWindowVisible(window) != show)
                ShowWindow(window, show ? ShowWithoutActivation : Hide);
            return;
        }
    }

    [DllImport("kernel32.dll")]
    private static extern uint GetCurrentProcessId();

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern IntPtr FindWindowEx(IntPtr parent, IntPtr after, string className, string? title);

    [DllImport("user32.dll")]
    private static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);

    [DllImport("user32.dll")]
    private static extern bool IsWindowVisible(IntPtr window);

    [DllImport("user32.dll")]
    private static extern bool ShowWindow(IntPtr window, int command);
}
