// The hidden player's screen stays on the background. Only a request for the
// native camera stack produces the shop and its upper-canvas confirmation.
namespace UnityEngine
{
    internal static class Screen
    {
        internal static int width => 1920;
        internal static int height => 1080;
    }

    internal sealed class Camera
    {
        internal static Camera main { get; } = new();
        internal RenderTexture? targetTexture;
    }

    internal sealed class RenderTexture
    {
        internal static RenderTexture active = new();
        internal static int Outstanding;
        internal byte[] Pixels = "background"u8.ToArray();
        internal static RenderTexture GetTemporary(int width, int height, int depth)
        {
            Outstanding++;
            return new RenderTexture();
        }
        internal static void ReleaseTemporary(RenderTexture target) => Outstanding--;
    }

    internal enum TextureFormat { RGB24 }
    internal record struct Rect(int X, int Y, int Width, int Height);
    internal sealed class Texture2D
    {
        internal static int Outstanding;
        private byte[] pixels = [];
        internal TextureFormat graphicsFormat { get; }
        internal Texture2D(int width, int height, TextureFormat format, bool mipmaps)
        {
            graphicsFormat = format;
            Outstanding++;
        }
        internal void ReadPixels(Rect area, int x, int y, bool mipmaps) => pixels = RenderTexture.active.Pixels;
        internal byte[] GetRawTextureData() => pixels;
        internal void Destroy() => Outstanding--;
    }

    internal static class ImageConversion
    {
        internal static byte[] EncodeArrayToJPG(byte[] pixels, TextureFormat format, uint width, uint height,
            uint rowBytes, int quality) => pixels;
    }
}

namespace UnityEngine.Rendering
{
    internal static class RenderPipeline
    {
        internal sealed class StandardRequest
        {
            internal required RenderTexture destination;
        }
        internal static bool SupportsRenderRequest(Camera camera, StandardRequest request) => camera == Camera.main;
        internal static void SubmitRenderRequest(Camera camera, StandardRequest request)
        {
            camera.targetTexture = request.destination;
            request.destination.Pixels = "my-shop+confirmation"u8.ToArray();
        }
    }
}
