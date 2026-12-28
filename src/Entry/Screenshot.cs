using System;
using System.Threading.Tasks;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.Rendering;

namespace WitchCompanion;

internal sealed partial class CompanionDriver
{
    private static Task<JObject> CaptureFrame(string id)
    {
        // A hidden player's backbuffer can contain just the background. URP's
        // StandardRequest renders the full Main Camera stack into our own texture,
        // including UpperUI Camera (the native confirmation window).
        var camera = Camera.main;
        int width = Screen.width, height = Screen.height;
        if (camera == null || width <= 0 || height <= 0) return Task.FromResult(Receipt(id, "unavailable"));
        const int limit = 1600;
        int longest = Math.Max(width, height);
        if (longest > limit)
        {
            width = Math.Max(1, width * limit / longest);
            height = Math.Max(1, height * limit / longest);
        }

        var previous = RenderTexture.active;
        var previousTarget = camera.targetTexture;
        RenderTexture? target = null;
        Texture2D? frame = null;
        try
        {
            target = RenderTexture.GetTemporary(width, height, 24);
            var request = new RenderPipeline.StandardRequest { destination = target };
            if (!RenderPipeline.SupportsRenderRequest(camera, request)) return Task.FromResult(Receipt(id, "unavailable"));
            RenderPipeline.SubmitRenderRequest(camera, request);
            RenderTexture.active = target;
            frame = new Texture2D(width, height, TextureFormat.RGB24, false);
            frame.ReadPixels(new Rect(0, 0, width, height), 0, 0, false);

            // Copy while the texture is alive. Only the array encoder runs off the Unity thread.
            byte[] pixels = frame.GetRawTextureData();
            var format = frame.graphicsFormat;
            return Task.Run(() =>
            {
                byte[] jpeg = ImageConversion.EncodeArrayToJPG(pixels, format, (uint)width, (uint)height, 0, 82);
                if (jpeg == null || jpeg.Length == 0) return Receipt(id, "unavailable");
                var reply = Receipt(id, "ok");
                reply["width"] = width;
                reply["height"] = height;
                reply["jpeg"] = Convert.ToBase64String(jpeg);
                return reply;
            });
        }
        catch (UnityException error)
        {
            Debug.LogWarning($"[WitchCompanion] Screenshot unavailable: {error.Message}");
            return Task.FromResult(Receipt(id, "unavailable"));
        }
        finally
        {
            // URP changes targetTexture while processing the request and may throw before restoring it.
            if (camera.targetTexture != previousTarget) camera.targetTexture = previousTarget;
            RenderTexture.active = previous;
            if (target != null) RenderTexture.ReleaseTemporary(target);
            if (frame != null) Destroy(frame);
        }
    }
}
