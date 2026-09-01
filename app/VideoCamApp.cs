using System;
using System.ComponentModel;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace VideoCamApp
{
    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            if (args != null && args.Length == 1 && string.Equals(args[0], "--self-test", StringComparison.OrdinalIgnoreCase))
            {
                return SelfTest.Run();
            }

            string root;
            try
            {
                root = RootLocator.Find(AppDomain.CurrentDomain.BaseDirectory);
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "VideoCam could not find its project runtime.\n\n" + ex.Message,
                    "VideoCam",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
                return 1;
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (MainForm form = new MainForm(root))
            {
                Application.Run(form);
            }
            return 0;
        }
    }

    internal static class RootLocator
    {
        internal static string Find(string startPath)
        {
            string current = Path.GetFullPath(startPath);
            if (!Directory.Exists(current))
            {
                current = Path.GetDirectoryName(current);
            }

            for (int depth = 0; !string.IsNullOrEmpty(current) && depth < 12; depth++)
            {
                string source = Path.Combine(current, "src", "videocam.py");
                string python = Path.Combine(current, "runtime", ".venv", "Scripts", "python.exe");
                if (File.Exists(source) && File.Exists(python))
                {
                    return current;
                }
                DirectoryInfo parent = Directory.GetParent(current);
                if (parent == null)
                {
                    break;
                }
                current = parent.FullName;
            }

            throw new InvalidOperationException(
                "Start the app from the VideoCam folder that contains src\\videocam.py and runtime\\.venv\\Scripts\\python.exe.");
        }

        internal static string PythonPath(string root)
        {
            return Path.Combine(root, "runtime", ".venv", "Scripts", "python.exe");
        }

        internal static void Validate(string root)
        {
            if (!File.Exists(Path.Combine(root, "src", "videocam.py")))
            {
                throw new InvalidOperationException("The Python engine source is missing.");
            }
            if (!File.Exists(PythonPath(root)))
            {
                throw new InvalidOperationException("The installed Python runtime is missing. Run Install.cmd first.");
            }
        }
    }

    internal sealed class EngineStatus
    {
        internal string State = "disconnected";
        internal bool Connected;
        internal bool SessionActive;
        internal bool CleanupPending;
        internal int Decoded;
        internal int Dropped;
        internal string ErrorMessage = "";

        internal EngineStatus Copy()
        {
            return new EngineStatus
            {
                State = State,
                Connected = Connected,
                SessionActive = SessionActive,
                CleanupPending = CleanupPending,
                Decoded = Decoded,
                Dropped = Dropped,
                ErrorMessage = ErrorMessage
            };
        }
    }

    internal sealed class EngineEvent
    {
        internal string State;
        internal string ErrorCode;
        internal string ErrorMessage;
        internal bool PreviewReady;
        internal bool PreviewUnavailable;
        internal PreviewDescriptor Preview;
        internal string PreviewMessage;
        internal int Decoded = -1;
        internal int Dropped = -1;
        internal bool CleanupKnown;
        internal bool CleanupPending;
        internal bool ForwardRemoved;
        internal bool ProcessStopped;
        internal bool Connected;
        internal bool ProcessExited;
        internal bool TerminalEventReceived;

        internal static EngineEvent StateEvent(string state, bool connected)
        {
            return new EngineEvent { State = state, Connected = connected };
        }

        internal static EngineEvent Error(string code, string message)
        {
            return new EngineEvent { State = "error", ErrorCode = code, ErrorMessage = message };
        }

        internal static EngineEvent PreviewWarning(string message)
        {
            return new EngineEvent
            {
                State = "preview_unavailable",
                PreviewUnavailable = true,
                PreviewMessage = message
            };
        }

        internal static EngineEvent ProcessExit(bool terminalEventReceived)
        {
            return new EngineEvent
            {
                State = "process_exited",
                ProcessExited = true,
                TerminalEventReceived = terminalEventReceived
            };
        }
    }

    internal static class JsonProtocol
    {
        internal static bool TryObject(string line, out Dictionary<string, object> result)
        {
            result = null;
            if (string.IsNullOrWhiteSpace(line))
            {
                return false;
            }
            try
            {
                JsonReader reader = new JsonReader(line);
                object value = reader.ReadValue();
                reader.SkipWhitespace();
                if (!reader.End || !(value is Dictionary<string, object>))
                {
                    return false;
                }
                result = (Dictionary<string, object>)value;
                return true;
            }
            catch (Exception)
            {
                return false;
            }
        }

        internal static string StringValue(Dictionary<string, object> map, string key)
        {
            object value;
            if (map != null && map.TryGetValue(key, out value) && value is string)
            {
                return (string)value;
            }
            return "";
        }

        internal static Dictionary<string, object> ObjectValue(Dictionary<string, object> map, string key)
        {
            object value;
            if (map != null && map.TryGetValue(key, out value))
            {
                return value as Dictionary<string, object>;
            }
            return null;
        }

        internal static bool BoolValue(Dictionary<string, object> map, string key, bool fallback)
        {
            object value;
            if (map != null && map.TryGetValue(key, out value) && value is bool)
            {
                return (bool)value;
            }
            return fallback;
        }

        internal static bool TryStrictInt(Dictionary<string, object> map, string key, out int result)
        {
            result = 0;
            object value;
            if (map == null || !map.TryGetValue(key, out value) || value is bool || !(value is long))
            {
                return false;
            }
            long number = (long)value;
            if (number < int.MinValue || number > int.MaxValue)
            {
                return false;
            }
            result = (int)number;
            return true;
        }

        internal static int IntValue(Dictionary<string, object> map, string key, int fallback)
        {
            object value;
            if (map != null && map.TryGetValue(key, out value))
            {
                if (value is int)
                {
                    return (int)value;
                }
                if (value is long)
                {
                    long number = (long)value;
                    if (number <= int.MaxValue && number >= int.MinValue)
                    {
                        return (int)number;
                    }
                }
                if (value is double)
                {
                    return (int)(double)value;
                }
            }
            return fallback;
        }

        internal static string SanitizeMessage(string message)
        {
            if (string.IsNullOrWhiteSpace(message))
            {
                return "The camera engine reported an unspecified error.";
            }
            string clean = message.Trim();
            if (clean.IndexOf("serial", StringComparison.OrdinalIgnoreCase) >= 0 ||
                clean.IndexOf("transport id", StringComparison.OrdinalIgnoreCase) >= 0 ||
                clean.IndexOf("transport_id", StringComparison.OrdinalIgnoreCase) >= 0)
            {
                return "The USB device identity could not be used safely. Reconnect the tablet and try again.";
            }
            StringBuilder builder = new StringBuilder();
            for (int i = 0; i < clean.Length && builder.Length < 180; i++)
            {
                char c = clean[i];
                if (!char.IsControl(c))
                {
                    builder.Append(c);
                }
            }
            return builder.ToString();
        }

        internal static EngineStatus ParseStatus(string line)
        {
            Dictionary<string, object> root;
            if (!TryObject(line, out root))
            {
                throw new InvalidDataException("The engine returned an invalid status response.");
            }
            if (!HasProtocolVersion(root))
            {
                throw new InvalidDataException("The engine returned an unsupported status protocol version.");
            }

            EngineStatus status = new EngineStatus();
            string state = StringValue(root, "status");
            if (string.IsNullOrEmpty(state))
            {
                state = StringValue(root, "state");
            }
            if (!string.IsNullOrEmpty(state))
            {
                status.State = state;
            }
            status.Connected = BoolValue(root, "connected", false);
            Dictionary<string, object> device = ObjectValue(root, "device");
            if (device != null)
            {
                status.Connected = BoolValue(device, "connected", status.Connected);
            }
            Dictionary<string, object> session = ObjectValue(root, "session");
            if (session != null)
            {
                status.SessionActive = BoolValue(session, "active", false);
                status.CleanupPending = BoolValue(session, "cleanup_pending", false) ||
                    BoolValue(session, "cleanupPending", false);
            }
            status.SessionActive = BoolValue(root, "session_active", status.SessionActive);
            status.CleanupPending = BoolValue(root, "cleanup_pending", status.CleanupPending);
            Dictionary<string, object> stats = ObjectValue(root, "stats");
            status.Decoded = IntValue(stats, "decoded", IntValue(root, "decoded", 0));
            status.Dropped = IntValue(stats, "dropped", IntValue(root, "dropped", 0));
            Dictionary<string, object> error = ObjectValue(root, "error");
            status.ErrorMessage = error == null ? StringValue(root, "error") : StringValue(error, "message");
            if (string.Equals(status.State, "connected", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(status.State, "starting_stream", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(status.State, "streaming", StringComparison.OrdinalIgnoreCase))
            {
                status.Connected = true;
            }
            if (string.Equals(status.State, "cleanup_pending", StringComparison.OrdinalIgnoreCase))
            {
                status.CleanupPending = true;
            }
            status.ErrorMessage = string.IsNullOrEmpty(status.ErrorMessage) ? "" : SanitizeMessage(status.ErrorMessage);
            return status;
        }

        internal static EngineEvent ParseEvent(string line)
        {
            Dictionary<string, object> root;
            if (!TryObject(line, out root))
            {
                return null;
            }
            if (!HasProtocolVersion(root))
            {
                return null;
            }

            string eventName = StringValue(root, "event");
            if (string.Equals(eventName, "preview_ready", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(StringValue(root, "state"), "preview_ready", StringComparison.OrdinalIgnoreCase))
            {
                PreviewDescriptor descriptor;
                string previewError;
                if (PreviewDescriptor.TryParse(ObjectValue(root, "preview"), out descriptor, out previewError))
                {
                    return new EngineEvent
                    {
                        State = "preview_ready",
                        PreviewReady = true,
                        Preview = descriptor
                    };
                }
                return EngineEvent.PreviewWarning(previewError);
            }
            if (string.Equals(eventName, "preview_unavailable", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(StringValue(root, "state"), "preview_unavailable", StringComparison.OrdinalIgnoreCase))
            {
                string message = StringValue(root, "message");
                Dictionary<string, object> error = ObjectValue(root, "error");
                if (string.IsNullOrEmpty(message) && error != null)
                {
                    message = StringValue(error, "message");
                }
                return EngineEvent.PreviewWarning(string.IsNullOrEmpty(message)
                    ? "Live preview is unavailable. The USB camera output remains active."
                    : message);
            }

            string state = StringValue(root, "state");
            if (string.IsNullOrEmpty(state))
            {
                state = StringValue(root, "status");
            }
            if (string.IsNullOrEmpty(state))
            {
                state = StringValue(root, "event");
            }
            EngineEvent result = EngineEvent.StateEvent(state, false);
            result.Connected = string.Equals(state, "connected", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(state, "starting_stream", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(state, "streaming", StringComparison.OrdinalIgnoreCase);

            Dictionary<string, object> stats = ObjectValue(root, "stats");
            result.Decoded = IntValue(stats, "decoded", IntValue(root, "decoded", -1));
            result.Dropped = IntValue(stats, "dropped", IntValue(root, "dropped", -1));
            if (string.Equals(state, "error", StringComparison.OrdinalIgnoreCase))
            {
                Dictionary<string, object> error = ObjectValue(root, "error");
                result.ErrorCode = error == null ? StringValue(root, "code") : StringValue(error, "code");
                result.ErrorMessage = error == null ? StringValue(root, "message") : StringValue(error, "message");
                result.ErrorMessage = SanitizeMessage(result.ErrorMessage);
            }
            if (string.Equals(state, "stopped", StringComparison.OrdinalIgnoreCase))
            {
                Dictionary<string, object> cleanup = ObjectValue(root, "cleanup");
                result.CleanupKnown = cleanup != null;
                result.CleanupPending = cleanup == null
                    ? BoolValue(root, "cleanup_pending", false)
                    : BoolValue(cleanup, "pending", false);
                result.ForwardRemoved = cleanup == null
                    ? BoolValue(root, "forward_removed", false)
                    : BoolValue(cleanup, "mapping_removed", BoolValue(cleanup, "forward_removed", false));
                result.ProcessStopped = cleanup == null
                    ? BoolValue(root, "process_stopped", false)
                    : BoolValue(cleanup, "process_stopped", false);
            }
            return result;
        }

        private static bool HasProtocolVersion(Dictionary<string, object> map)
        {
            object version;
            if (map == null || !map.TryGetValue("version", out version))
            {
                return false;
            }
            if (version is bool || !(version is long))
            {
                return false;
            }
            return (long)version == 1L;
        }

        private sealed class JsonReader
        {
            private readonly string _text;
            private int _position;

            internal JsonReader(string text)
            {
                _text = text;
                _position = 0;
            }

            internal bool End
            {
                get { return _position >= _text.Length; }
            }

            internal void SkipWhitespace()
            {
                while (!End && char.IsWhiteSpace(_text[_position]))
                {
                    _position++;
                }
            }

            internal object ReadValue()
            {
                SkipWhitespace();
                if (End)
                {
                    throw new InvalidDataException("Unexpected end of JSON.");
                }
                char c = _text[_position];
                if (c == '{') return ReadObject();
                if (c == '[') return ReadArray();
                if (c == '"') return ReadString();
                if (c == 't' && ReadLiteral("true")) return true;
                if (c == 'f' && ReadLiteral("false")) return false;
                if (c == 'n' && ReadLiteral("null")) return null;
                return ReadNumber();
            }

            private Dictionary<string, object> ReadObject()
            {
                Dictionary<string, object> map = new Dictionary<string, object>(StringComparer.OrdinalIgnoreCase);
                Expect('{');
                SkipWhitespace();
                if (Take('}')) return map;
                while (true)
                {
                    SkipWhitespace();
                    string key = ReadString();
                    SkipWhitespace();
                    Expect(':');
                    map[key] = ReadValue();
                    SkipWhitespace();
                    if (Take('}')) return map;
                    Expect(',');
                }
            }

            private List<object> ReadArray()
            {
                List<object> list = new List<object>();
                Expect('[');
                SkipWhitespace();
                if (Take(']')) return list;
                while (true)
                {
                    list.Add(ReadValue());
                    SkipWhitespace();
                    if (Take(']')) return list;
                    Expect(',');
                }
            }

            private string ReadString()
            {
                Expect('"');
                StringBuilder builder = new StringBuilder();
                while (!End)
                {
                    char c = _text[_position++];
                    if (c == '"') return builder.ToString();
                    if (c == '\\')
                    {
                        if (End) throw new InvalidDataException("Invalid JSON escape.");
                        char escaped = _text[_position++];
                        switch (escaped)
                        {
                            case '"': builder.Append('"'); break;
                            case '\\': builder.Append('\\'); break;
                            case '/': builder.Append('/'); break;
                            case 'b': builder.Append('\b'); break;
                            case 'f': builder.Append('\f'); break;
                            case 'n': builder.Append('\n'); break;
                            case 'r': builder.Append('\r'); break;
                            case 't': builder.Append('\t'); break;
                            case 'u':
                                if (_position + 4 > _text.Length) throw new InvalidDataException("Invalid JSON unicode escape.");
                                string hex = _text.Substring(_position, 4);
                                builder.Append((char)Convert.ToInt32(hex, 16));
                                _position += 4;
                                break;
                            default: throw new InvalidDataException("Invalid JSON escape.");
                        }
                    }
                    else
                    {
                        builder.Append(c);
                    }
                }
                throw new InvalidDataException("Unterminated JSON string.");
            }

            private object ReadNumber()
            {
                int start = _position;
                if (_text[_position] == '-') _position++;
                while (!End && char.IsDigit(_text[_position])) _position++;
                bool fraction = false;
                if (!End && _text[_position] == '.')
                {
                    fraction = true;
                    _position++;
                    while (!End && char.IsDigit(_text[_position])) _position++;
                }
                if (!End && (_text[_position] == 'e' || _text[_position] == 'E'))
                {
                    fraction = true;
                    _position++;
                    if (!End && (_text[_position] == '+' || _text[_position] == '-')) _position++;
                    while (!End && char.IsDigit(_text[_position])) _position++;
                }
                if (start == _position) throw new InvalidDataException("Invalid JSON value.");
                string number = _text.Substring(start, _position - start);
                if (fraction) return double.Parse(number, System.Globalization.CultureInfo.InvariantCulture);
                return long.Parse(number, System.Globalization.CultureInfo.InvariantCulture);
            }

            private bool ReadLiteral(string literal)
            {
                if (_position + literal.Length > _text.Length ||
                    !string.Equals(_text.Substring(_position, literal.Length), literal, StringComparison.Ordinal))
                {
                    return false;
                }
                _position += literal.Length;
                return true;
            }

            private bool Take(char expected)
            {
                if (!End && _text[_position] == expected)
                {
                    _position++;
                    return true;
                }
                return false;
            }

            private void Expect(char expected)
            {
                if (!Take(expected)) throw new InvalidDataException("Invalid JSON structure.");
            }
        }
    }

    internal sealed class PreviewDescriptor
    {
        internal const string Transport = "named_memory_map";
        internal const string PixelFormat = "BGRA32";
        internal const string MapPrefix = "Local\\VideoCam.Preview.v1.";
        internal const int Width = 320;
        internal const int Height = 180;
        internal const int Stride = Width * 4;
        internal const int HeaderBytes = 64;
        internal const int SlotCount = 2;
        internal const int SlotBytes = Stride * Height;
        internal const int MapBytes = HeaderBytes + SlotCount * SlotBytes;
        internal const int Fps = 4;
        internal static readonly byte[] Magic = Encoding.ASCII.GetBytes("VCAMPRV1");
        private static readonly Regex MapNamePattern = new Regex(
            @"^Local\\VideoCam\.Preview\.v1\.\d+\.[0-9a-f]+$",
            RegexOptions.CultureInvariant | RegexOptions.IgnoreCase);

        internal readonly string Name;
        internal readonly int WidthValue;
        internal readonly int HeightValue;
        internal readonly int StrideValue;
        internal readonly int FpsValue;
        internal readonly int HeaderBytesValue;
        internal readonly int SlotCountValue;
        internal readonly int SlotBytesValue;

        private PreviewDescriptor(
            string name,
            int width,
            int height,
            int stride,
            int fps,
            int headerBytes,
            int slotCount,
            int slotBytes)
        {
            Name = name;
            WidthValue = width;
            HeightValue = height;
            StrideValue = stride;
            FpsValue = fps;
            HeaderBytesValue = headerBytes;
            SlotCountValue = slotCount;
            SlotBytesValue = slotBytes;
        }

        internal static bool TryParse(
            Dictionary<string, object> payload,
            out PreviewDescriptor descriptor,
            out string error)
        {
            descriptor = null;
            error = "Live preview metadata was rejected. The USB camera output remains active.";
            if (payload == null ||
                !string.Equals(JsonProtocol.StringValue(payload, "transport"), Transport, StringComparison.Ordinal))
            {
                error = "Live preview uses an unsupported transport. The USB camera output remains active.";
                return false;
            }

            string name = JsonProtocol.StringValue(payload, "name");
            if (string.IsNullOrEmpty(name) || name.Length > 128 || !MapNamePattern.IsMatch(name))
            {
                error = "Live preview map identity was rejected. The USB camera output remains active.";
                return false;
            }

            int width;
            int height;
            int stride;
            int fps;
            int headerBytes;
            int slotCount;
            int slotBytes;
            if (!JsonProtocol.TryStrictInt(payload, "width", out width) ||
                !JsonProtocol.TryStrictInt(payload, "height", out height) ||
                !JsonProtocol.TryStrictInt(payload, "stride", out stride) ||
                !JsonProtocol.TryStrictInt(payload, "fps", out fps) ||
                !JsonProtocol.TryStrictInt(payload, "header_bytes", out headerBytes) ||
                !JsonProtocol.TryStrictInt(payload, "slot_count", out slotCount) ||
                !JsonProtocol.TryStrictInt(payload, "slot_bytes", out slotBytes))
            {
                error = "Live preview metadata was incomplete. The USB camera output remains active.";
                return false;
            }
            if (!string.Equals(JsonProtocol.StringValue(payload, "pixel_format"), PixelFormat, StringComparison.Ordinal))
            {
                error = "Live preview pixel format was rejected. The USB camera output remains active.";
                return false;
            }
            long mapBytes = (long)headerBytes + ((long)slotCount * slotBytes);
            if (width != Width || height != Height || stride != Stride || fps != Fps ||
                headerBytes != HeaderBytes || slotCount != SlotCount || slotBytes != SlotBytes ||
                mapBytes != MapBytes)
            {
                error = "Live preview dimensions were rejected. The USB camera output remains active.";
                return false;
            }

            descriptor = new PreviewDescriptor(
                name,
                width,
                height,
                stride,
                fps,
                headerBytes,
                slotCount,
                slotBytes);
            error = "";
            return true;
        }
    }

    internal static class PreviewBuffer
    {
        private const int VersionOffset = 8;
        private const int WidthOffset = 12;
        private const int HeightOffset = 16;
        private const int StrideOffset = 20;
        private const int SlotCountOffset = 24;
        private const int SlotBytesOffset = 28;
        private const int ActiveSlotOffset = 32;
        private const int SequenceZeroOffset = 40;
        private const int SequenceOneOffset = 48;
        private const int FrameCounterOffset = 56;
        private const int FirstSlotOffset = PreviewDescriptor.HeaderBytes;

        internal static bool TryRead(byte[] mapping, byte[] frameBuffer, out ulong frameCounter)
        {
            frameCounter = 0;
            if (mapping == null || frameBuffer == null ||
                mapping.Length < PreviewDescriptor.MapBytes ||
                frameBuffer.Length < PreviewDescriptor.SlotBytes)
            {
                return false;
            }
            if (!HasMagic(mapping) ||
                ReadUInt32(mapping, VersionOffset) != 1U ||
                ReadUInt32(mapping, WidthOffset) != PreviewDescriptor.Width ||
                ReadUInt32(mapping, HeightOffset) != PreviewDescriptor.Height ||
                ReadUInt32(mapping, StrideOffset) != PreviewDescriptor.Stride ||
                ReadUInt32(mapping, SlotCountOffset) != PreviewDescriptor.SlotCount ||
                ReadUInt32(mapping, SlotBytesOffset) != PreviewDescriptor.SlotBytes ||
                ReadUInt32(mapping, 36) != 0U)
            {
                return false;
            }

            uint active = ReadUInt32(mapping, ActiveSlotOffset);
            if (active >= PreviewDescriptor.SlotCount)
            {
                return false;
            }
            int sequenceOffset = active == 0 ? SequenceZeroOffset : SequenceOneOffset;
            ulong before = ReadUInt64(mapping, sequenceOffset);
            if ((before & 1UL) != 0UL)
            {
                return false;
            }
            int slotOffset = FirstSlotOffset + ((int)active * PreviewDescriptor.SlotBytes);
            Buffer.BlockCopy(mapping, slotOffset, frameBuffer, 0, PreviewDescriptor.SlotBytes);
            ulong after = ReadUInt64(mapping, sequenceOffset);
            if (before != after || (after & 1UL) != 0UL)
            {
                return false;
            }
            frameCounter = ReadUInt64(mapping, FrameCounterOffset);
            return true;
        }

        private static bool HasMagic(byte[] mapping)
        {
            for (int i = 0; i < PreviewDescriptor.Magic.Length; i++)
            {
                if (mapping[i] != PreviewDescriptor.Magic[i]) return false;
            }
            return true;
        }

        private static uint ReadUInt32(byte[] buffer, int offset)
        {
            return (uint)(buffer[offset] |
                (buffer[offset + 1] << 8) |
                (buffer[offset + 2] << 16) |
                (buffer[offset + 3] << 24));
        }

        private static ulong ReadUInt64(byte[] buffer, int offset)
        {
            uint low = ReadUInt32(buffer, offset);
            uint high = ReadUInt32(buffer, offset + 4);
            return ((ulong)high << 32) | low;
        }
    }

    internal sealed class PreviewReader : IDisposable
    {
        private const int OpenRetryMilliseconds = 650;
        private readonly PreviewDescriptor _descriptor;
        private readonly byte[] _frameBuffer = new byte[PreviewDescriptor.SlotBytes];
        private readonly Bitmap _bitmap = new Bitmap(
            PreviewDescriptor.Width,
            PreviewDescriptor.Height,
            PixelFormat.Format32bppArgb);
        private MemoryMappedFile _map;
        private MemoryMappedViewAccessor _accessor;
        private DateTime _nextOpenAttemptUtc;
        private ulong _frameCounter;
        private bool _hasFrame;
        private bool _disposed;
        private string _status = "Waiting for preview data…";

        internal PreviewReader(PreviewDescriptor descriptor)
        {
            if (descriptor == null) throw new ArgumentNullException("descriptor");
            _descriptor = descriptor;
        }

        internal PreviewDescriptor Descriptor { get { return _descriptor; } }

        internal Bitmap Bitmap { get { return _bitmap; } }

        internal bool HasFrame { get { return _hasFrame; } }

        internal ulong FrameCounter { get { return _frameCounter; } }

        internal string Status { get { return _status; } }

        internal bool Refresh()
        {
            if (_disposed) return false;
            if (!EnsureMapping()) return false;

            for (int attempt = 0; attempt < 3; attempt++)
            {
                try
                {
                    ulong counter;
                    if (!TryReadAccessor(out counter))
                    {
                        continue;
                    }
                    PaintFrame();
                    _frameCounter = counter;
                    _hasFrame = true;
                    _status = "Live · frame " + counter.ToString();
                    return true;
                }
                catch (FileNotFoundException)
                {
                    MappingGone();
                    return false;
                }
                catch (IOException)
                {
                    MappingGone();
                    return false;
                }
                catch (UnauthorizedAccessException)
                {
                    MappingGone();
                    return false;
                }
                catch (ObjectDisposedException)
                {
                    MappingGone();
                    return false;
                }
                catch (ArgumentException)
                {
                    MappingGone();
                    return false;
                }
            }
            if (!_hasFrame)
            {
                _status = "Waiting for a complete preview frame…";
            }
            return false;
        }

        private bool EnsureMapping()
        {
            if (_accessor != null) return true;
            if (DateTime.UtcNow < _nextOpenAttemptUtc) return false;
            _nextOpenAttemptUtc = DateTime.UtcNow.AddMilliseconds(OpenRetryMilliseconds);
            try
            {
                MemoryMappedFile map = MemoryMappedFile.OpenExisting(
                    _descriptor.Name,
                    MemoryMappedFileRights.Read);
                MemoryMappedViewAccessor accessor = map.CreateViewAccessor(
                    0,
                    PreviewDescriptor.MapBytes,
                    MemoryMappedFileAccess.Read);
                if (accessor.Capacity < PreviewDescriptor.MapBytes)
                {
                    accessor.Dispose();
                    map.Dispose();
                    _status = "Preview map is too small; camera output remains active.";
                    return false;
                }
                _map = map;
                _accessor = accessor;
                _status = "Preview channel connected…";
                return true;
            }
            catch (FileNotFoundException)
            {
                _status = "Waiting for the optional local preview…";
                return false;
            }
            catch (IOException)
            {
                _status = "Waiting for the optional local preview…";
                return false;
            }
            catch (UnauthorizedAccessException)
            {
                _status = "Preview access was unavailable; camera output remains active.";
                return false;
            }
            catch (ArgumentException)
            {
                _status = "Preview map identity was rejected; camera output remains active.";
                return false;
            }
        }

        private bool TryReadAccessor(out ulong frameCounter)
        {
            frameCounter = 0;
            if (_accessor == null || _accessor.Capacity < PreviewDescriptor.MapBytes)
            {
                return false;
            }
            for (int i = 0; i < 8; i++)
            {
                if (_accessor.ReadByte(i) != PreviewDescriptor.Magic[i])
                {
                    return false;
                }
            }
            if (_accessor.ReadUInt32(8) != 1U ||
                _accessor.ReadUInt32(12) != PreviewDescriptor.Width ||
                _accessor.ReadUInt32(16) != PreviewDescriptor.Height ||
                _accessor.ReadUInt32(20) != PreviewDescriptor.Stride ||
                _accessor.ReadUInt32(24) != PreviewDescriptor.SlotCount ||
                _accessor.ReadUInt32(28) != PreviewDescriptor.SlotBytes ||
                _accessor.ReadUInt32(36) != 0U)
            {
                return false;
            }
            uint active = _accessor.ReadUInt32(32);
            if (active >= PreviewDescriptor.SlotCount) return false;
            long sequenceOffset = active == 0 ? 40L : 48L;
            ulong before = _accessor.ReadUInt64(sequenceOffset);
            if ((before & 1UL) != 0UL) return false;
            long slotOffset = PreviewDescriptor.HeaderBytes + ((long)active * PreviewDescriptor.SlotBytes);
            int copied = _accessor.ReadArray(slotOffset, _frameBuffer, 0, PreviewDescriptor.SlotBytes);
            ulong after = _accessor.ReadUInt64(sequenceOffset);
            if (copied != PreviewDescriptor.SlotBytes || before != after || (after & 1UL) != 0UL)
            {
                return false;
            }
            frameCounter = _accessor.ReadUInt64(56);
            return true;
        }

        private void PaintFrame()
        {
            Rectangle rectangle = new Rectangle(0, 0, PreviewDescriptor.Width, PreviewDescriptor.Height);
            BitmapData data = null;
            try
            {
                data = _bitmap.LockBits(rectangle, ImageLockMode.WriteOnly, PixelFormat.Format32bppArgb);
                if (Math.Abs(data.Stride) == PreviewDescriptor.Stride)
                {
                    Marshal.Copy(_frameBuffer, 0, data.Scan0, PreviewDescriptor.SlotBytes);
                    return;
                }

                int rowBytes = PreviewDescriptor.Stride;
                for (int row = 0; row < PreviewDescriptor.Height; row++)
                {
                    IntPtr destination = data.Stride >= 0
                        ? IntPtr.Add(data.Scan0, row * data.Stride)
                        : IntPtr.Add(data.Scan0, (PreviewDescriptor.Height - 1 - row) * -data.Stride);
                    Marshal.Copy(_frameBuffer, row * rowBytes, destination, rowBytes);
                }
            }
            finally
            {
                if (data != null) _bitmap.UnlockBits(data);
            }
        }

        private void MappingGone()
        {
            DisposeMapping();
            _status = "Preview channel ended; camera output remains active.";
        }

        private void DisposeMapping()
        {
            if (_accessor != null)
            {
                try { _accessor.Dispose(); } catch (Exception) { }
                _accessor = null;
            }
            if (_map != null)
            {
                try { _map.Dispose(); } catch (Exception) { }
                _map = null;
            }
        }

        public void Dispose()
        {
            if (_disposed) return;
            _disposed = true;
            DisposeMapping();
            _bitmap.Dispose();
        }
    }

    internal static class EngineArguments
    {
        internal static string Build(bool previewEnabled)
        {
            return "-B -m src.videocam --gui-json --width 1920 --height 1080 --fps 30 --bitrate 8000000" +
                (previewEnabled ? "" : " --no-preview");
        }
    }

    internal sealed class EngineClient : IDisposable
    {
        private const int StatusTimeoutMilliseconds = 5000;
        private const int RecoveryTimeoutMilliseconds = 10000;
        private const int KnownProcessExitWaitMilliseconds = 2000;
        private const int PipeDrainTimeoutMilliseconds = 2000;
        private readonly string _root;
        private readonly object _gate = new object();
        private Process _process;
        private bool _disposed;
        private bool _protocolErrorReported;
        private bool _terminalEventReceived;
        private bool _stopWorkerStarted;
        private bool _cleanupFailureRemembered;
        private string _cleanupFailureReason = "";

        internal event Action<EngineEvent> EventReceived;

        internal EngineClient(string root)
        {
            _root = root;
        }

        internal bool IsRunning
        {
            get
            {
                lock (_gate)
                {
                    return _process != null && !_process.HasExited;
                }
            }
        }

        internal bool CleanupFailureRemembered
        {
            get
            {
                lock (_gate)
                {
                    return _cleanupFailureRemembered;
                }
            }
        }

        internal string CleanupFailureReason
        {
            get
            {
                lock (_gate)
                {
                    return _cleanupFailureReason;
                }
            }
        }

        internal void Start(bool previewEnabled)
        {
            lock (_gate)
            {
                if (_disposed) throw new ObjectDisposedException("EngineClient");
                if (_process != null && !_process.HasExited) return;
                RootLocator.Validate(_root);
                _protocolErrorReported = false;
                _terminalEventReceived = false;
                _stopWorkerStarted = false;
                ProcessStartInfo start = new ProcessStartInfo
                {
                    FileName = RootLocator.PythonPath(_root),
                    Arguments = EngineArguments.Build(previewEnabled),
                    WorkingDirectory = _root,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardInput = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true
                };
                Process process = new Process { StartInfo = start, EnableRaisingEvents = true };
                process.OutputDataReceived += OnOutput;
                process.ErrorDataReceived += OnError;
                process.Exited += OnExited;
                try
                {
                    if (!process.Start())
                    {
                        throw new InvalidOperationException("The camera engine did not start.");
                    }
                    _process = process;
                    process.BeginOutputReadLine();
                    process.BeginErrorReadLine();
                }
                catch
                {
                    process.Dispose();
                    throw;
                }
            }
            Emit(EngineEvent.StateEvent("connecting", false));
        }

        internal void Stop()
        {
            Process process;
            bool startStopWorker = false;
            lock (_gate)
            {
                process = _process;
                if (process == null || process.HasExited)
                {
                    Emit(EngineEvent.ProcessExit(false));
                    return;
                }
                if (!_stopWorkerStarted)
                {
                    _stopWorkerStarted = true;
                    startStopWorker = true;
                }
            }
            if (!startStopWorker)
            {
                return;
            }

            Emit(EngineEvent.StateEvent("stopping", false));
            try
            {
                process.StandardInput.WriteLine("{\"version\":1,\"command\":\"stop\"}");
                process.StandardInput.Flush();
            }
            catch (Exception)
            {
                Emit(EngineEvent.Error("stop_command", "The camera engine did not accept the stop command."));
            }

            ThreadPool.QueueUserWorkItem(delegate(object ignored)
            {
                bool exited = false;
                try { exited = process.WaitForExit(6000); } catch (Exception) { }
                if (!exited)
                {
                    RunScopedStop();
                    try { exited = process.WaitForExit(3000); } catch (Exception) { }
                }
                if (!exited)
                {
                    EmitCleanupFailure(
                        "stop_timeout",
                        "Stop timed out. Reconnect the tablet, then run Stop-VideoCam.cmd.");
                }
            });
        }

        private void RunScopedStop()
        {
            Process recovery = null;
            try
            {
                ProcessStartInfo start = new ProcessStartInfo
                {
                    FileName = RootLocator.PythonPath(_root),
                    Arguments = "-B -m src.videocam --stop",
                    WorkingDirectory = _root,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true
                };
                recovery = Process.Start(start);
                if (recovery == null)
                {
                    EmitCleanupFailure(
                        "recovery_stop",
                        "The scoped cleanup command did not start.");
                    return;
                }

                string stdout;
                string stderr;
                if (!WaitForExitAndDrain(
                    recovery,
                    RecoveryTimeoutMilliseconds,
                    out stdout,
                    out stderr))
                {
                    EmitCleanupFailure(
                        "recovery_timeout",
                        "The scoped cleanup command timed out. Reconnect the tablet, then retry cleanup.");
                }
            }
            catch (Exception)
            {
                EmitCleanupFailure(
                    "recovery_stop",
                    "The scoped cleanup command could not run.");
            }
            finally
            {
                if (recovery != null) recovery.Dispose();
            }
        }

        private void OnOutput(object sender, DataReceivedEventArgs args)
        {
            if (string.IsNullOrWhiteSpace(args.Data)) return;
            EngineEvent parsed = JsonProtocol.ParseEvent(args.Data);
            if (parsed == null)
            {
                lock (_gate)
                {
                    if (_protocolErrorReported) return;
                    _protocolErrorReported = true;
                }
                Emit(EngineEvent.Error("protocol", "The camera engine sent an invalid status update."));
                return;
            }
            if (string.Equals(parsed.State, "stopped", StringComparison.OrdinalIgnoreCase))
            {
                lock (_gate)
                {
                    _terminalEventReceived = true;
                }
            }
            Emit(parsed);
        }

        private void OnError(object sender, DataReceivedEventArgs args)
        {
            // The Python engine's stderr is intentionally not surfaced. It may
            // contain an ADB serial or a path that is not useful to the user.
        }

        private void OnExited(object sender, EventArgs args)
        {
            Process process = sender as Process;
            bool terminalEventReceived;
            lock (_gate)
            {
                if (ReferenceEquals(_process, process)) _process = null;
                terminalEventReceived = _terminalEventReceived;
            }
            Emit(EngineEvent.ProcessExit(terminalEventReceived));
        }

        private void Emit(EngineEvent value)
        {
            Action<EngineEvent> handler = EventReceived;
            if (handler != null) handler(value);
        }

        private void EmitCleanupFailure(string code, string reason)
        {
            lock (_gate)
            {
                _cleanupFailureRemembered = true;
                _cleanupFailureReason = JsonProtocol.SanitizeMessage(reason);
            }
            Emit(EngineEvent.Error(code, reason));
        }

        internal EngineStatus QueryStatus()
        {
            RootLocator.Validate(_root);
            ProcessStartInfo start = new ProcessStartInfo
            {
                FileName = RootLocator.PythonPath(_root),
                Arguments = "-B -m src.videocam --status-json",
                WorkingDirectory = _root,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true
            };
            using (Process process = Process.Start(start))
            {
                if (process == null) throw new InvalidOperationException("The status command did not start.");
                string stdout;
                string stderr;
                if (!WaitForExitAndDrain(
                    process,
                    StatusTimeoutMilliseconds,
                    out stdout,
                    out stderr))
                {
                    throw new TimeoutException("The status check timed out. Reconnect the tablet and retry.");
                }
                string[] lines = stdout.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries);
                if (lines.Length != 1)
                {
                    throw new InvalidDataException("The engine status response was not exactly one JSON line.");
                }
                return JsonProtocol.ParseStatus(lines[0]);
            }
        }

        private static bool WaitForExitAndDrain(
            Process process,
            int timeoutMilliseconds,
            out string stdout,
            out string stderr)
        {
            stdout = "";
            stderr = "";
            if (process == null) return false;

            Task<string> stdoutTask = Task.Factory.StartNew(
                delegate { return ReadToEndSafe(process.StandardOutput); },
                CancellationToken.None,
                TaskCreationOptions.LongRunning,
                TaskScheduler.Default);
            Task<string> stderrTask = Task.Factory.StartNew(
                delegate { return ReadToEndSafe(process.StandardError); },
                CancellationToken.None,
                TaskCreationOptions.LongRunning,
                TaskScheduler.Default);

            bool exited = false;
            try { exited = process.WaitForExit(timeoutMilliseconds); }
            catch (Exception) { }

            if (!exited)
            {
                TerminateKnownProcess(process);
            }

            bool drained = WaitForReaders(stdoutTask, stderrTask, PipeDrainTimeoutMilliseconds);
            if (!exited || !drained)
            {
                if (!exited) TerminateKnownProcess(process);
                WaitForReaders(stdoutTask, stderrTask, KnownProcessExitWaitMilliseconds);
            }

            stdout = ReadTaskResult(stdoutTask);
            stderr = ReadTaskResult(stderrTask);
            return exited && drained;
        }

        private static bool WaitForReaders(Task<string> stdoutTask, Task<string> stderrTask, int timeoutMilliseconds)
        {
            try
            {
                return Task.WaitAll(new Task[] { stdoutTask, stderrTask }, timeoutMilliseconds);
            }
            catch (Exception)
            {
                return false;
            }
        }

        private static string ReadTaskResult(Task<string> task)
        {
            if (task == null || !task.IsCompleted || task.IsCanceled || task.IsFaulted) return "";
            try { return task.Result ?? ""; }
            catch (Exception) { return ""; }
        }

        private static string ReadToEndSafe(StreamReader reader)
        {
            try { return reader.ReadToEnd(); }
            catch (Exception) { return ""; }
        }

        private static void TerminateKnownProcess(Process process)
        {
            if (process == null) return;
            try
            {
                if (!process.HasExited) process.Kill();
            }
            catch (Exception) { }
            try { process.WaitForExit(KnownProcessExitWaitMilliseconds); }
            catch (Exception) { }
        }

        public void Dispose()
        {
            Process process;
            lock (_gate)
            {
                if (_disposed) return;
                _disposed = true;
                process = _process;
                _process = null;
            }
            if (process != null)
            {
                try { process.StandardInput.Close(); } catch (Exception) { }
                process.Dispose();
            }
        }
    }

    internal sealed class SignalPathControl : Control
    {
        private readonly Color _panel = Color.FromArgb(232, 225, 211);
        private readonly Color _line = Color.FromArgb(92, 101, 99);
        private readonly Color _muted = Color.FromArgb(73, 82, 81);
        private readonly Color _bright = Color.FromArgb(35, 41, 45);
        private readonly Color _green = Color.FromArgb(114, 190, 123);
        private bool _connected;
        private string _state = "Waiting for USB";

        internal SignalPathControl()
        {
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer, true);
            BackColor = _panel;
            AccessibleName = "Video signal path";
            AccessibleRole = AccessibleRole.Grouping;
        }

        internal void SetState(bool connected, string state)
        {
            _connected = connected;
            _state = state ?? "Waiting for USB";
            Invalidate();
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            using (Pen border = new Pen(Color.FromArgb(72, 82, 84)))
            using (Pen path = new Pen(_connected ? _green : _line, 2.0f))
            using (SolidBrush fill = new SolidBrush(_panel))
            using (SolidBrush bright = new SolidBrush(_bright))
            using (SolidBrush muted = new SolidBrush(_muted))
                using (SolidBrush green = new SolidBrush(_connected ? _green : _line))
            using (Font label = new Font("Segoe UI", 9.0f, FontStyle.Bold))
            using (Font detail = new Font("Consolas", 8.0f, FontStyle.Regular))
            {
                Rectangle bounds = new Rectangle(0, 0, Width - 1, Height - 1);
                g.FillRectangle(fill, bounds);
                g.DrawRectangle(border, bounds);
                int y = Height / 2 - 4;
                int left = 92;
                int right = Width - 92;
                int middle = Width / 2;
                g.DrawLine(path, left + 12, y, middle - 38, y);
                g.DrawLine(path, middle + 38, y, right - 12, y);
                DrawArrow(g, path, middle - 38, y);
                DrawArrow(g, path, right - 12, y);
                DrawNode(g, green, left, y);
                DrawNode(g, green, middle, y);
                DrawNode(g, green, right, y);
                DrawCentered(g, "DEVICE", label, bright, left, 22);
                DrawCentered(g, "FRONT CAMERA", label, bright, middle, 22);
                DrawCentered(g, "OBS CAMERA", label, bright, right, 22);
                DrawCentered(g, "OnePlus Pad OPD2203", detail, muted, left, Height - 32);
                DrawCentered(g, "Front camera (Camera2)", detail, muted, middle, Height - 32);
                DrawCentered(g, "OBS Virtual Camera", detail, muted, right, Height - 32);
                using (SolidBrush stateBrush = new SolidBrush(_connected ? _green : _muted))
                {
                    g.DrawString(_state.ToUpperInvariant(), detail, stateBrush, new PointF(14, 10));
                }
            }
        }

        private static void DrawNode(Graphics g, Brush brush, int x, int y)
        {
            g.FillEllipse(brush, new Rectangle(x - 9, y - 9, 18, 18));
            g.FillEllipse(Brushes.White, new Rectangle(x - 3, y - 3, 6, 6));
        }

        private static void DrawArrow(Graphics g, Pen pen, int x, int y)
        {
            g.DrawLine(pen, x, y, x - 7, y - 5);
            g.DrawLine(pen, x, y, x - 7, y + 5);
        }

        private static void DrawCentered(Graphics g, string text, Font font, Brush brush, int center, int y)
        {
            SizeF size = g.MeasureString(text, font);
            g.DrawString(text, font, brush, new PointF(center - size.Width / 2, y));
        }
    }

    internal sealed class LivePreviewControl : Control
    {
        private static readonly Color PreviewPutty = Color.FromArgb(226, 216, 199);
        private static readonly Color PreviewInk = Color.FromArgb(42, 48, 50);
        private static readonly Color PreviewMuted = Color.FromArgb(78, 85, 83);
        private PreviewReader _reader;
        private string _placeholder = "Preview is optional\nand stays local to this PC.";

        internal LivePreviewControl()
        {
            SetStyle(
                ControlStyles.UserPaint |
                ControlStyles.AllPaintingInWmPaint |
                ControlStyles.OptimizedDoubleBuffer |
                ControlStyles.ResizeRedraw,
                true);
            BackColor = PreviewPutty;
            AccessibleRole = AccessibleRole.Graphic;
            AccessibleName = "Live preview";
            AccessibleDescription = "Optional local preview of the front camera. Preview is disabled until the camera starts.";
            TabStop = false;
        }

        internal void SetReader(PreviewReader reader)
        {
            _reader = reader;
            if (reader != null)
            {
                _placeholder = "Waiting for the first\ncomplete preview frame…";
                AccessibleDescription = "Optional local preview of the front camera. " + reader.Status;
            }
            Invalidate();
        }

        internal void SetPlaceholder(string text)
        {
            _placeholder = string.IsNullOrEmpty(text)
                ? "Preview is optional\nand stays local to this PC."
                : text;
            AccessibleDescription = _placeholder.Replace("\n", " ");
            Invalidate();
        }

        internal void RefreshPreview()
        {
            if (_reader == null) return;
            _reader.Refresh();
            AccessibleDescription = "Optional local preview of the front camera. " + _reader.Status;
            Invalidate();
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.Clear(PreviewPutty);
            if (_reader != null && _reader.HasFrame)
            {
                Rectangle destination = ZoomRectangle(ClientRectangle, PreviewDescriptor.Width, PreviewDescriptor.Height);
                g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                g.PixelOffsetMode = PixelOffsetMode.Half;
                g.DrawImage(_reader.Bitmap, destination, 0, 0, PreviewDescriptor.Width, PreviewDescriptor.Height, GraphicsUnit.Pixel);
            }
            else
            {
                using (SolidBrush ink = new SolidBrush(PreviewInk))
                using (SolidBrush muted = new SolidBrush(PreviewMuted))
                using (Font heading = new Font("Segoe UI", 8.0f, FontStyle.Bold))
                using (Font detail = new Font("Segoe UI", 8.0f, FontStyle.Regular))
                {
                    g.DrawString("LOCAL PREVIEW", heading, ink, new PointF(15, 16));
                    string[] lines = _placeholder.Split(new[] { '\n' }, StringSplitOptions.None);
                    float y = 66;
                    for (int i = 0; i < lines.Length; i++)
                    {
                        SizeF size = g.MeasureString(lines[i], detail);
                        g.DrawString(lines[i], detail, muted, new PointF((Width - size.Width) / 2.0f, y));
                        y += 18;
                    }
                }
            }
            using (Pen border = new Pen(Color.FromArgb(110, 121, 115), 1.0f))
            {
                Rectangle borderBounds = new Rectangle(0, 0, Math.Max(0, Width - 1), Math.Max(0, Height - 1));
                g.DrawRectangle(border, borderBounds);
            }
        }

        private static Rectangle ZoomRectangle(Rectangle bounds, int sourceWidth, int sourceHeight)
        {
            if (bounds.Width <= 0 || bounds.Height <= 0) return Rectangle.Empty;
            double sourceAspect = (double)sourceWidth / sourceHeight;
            double targetAspect = (double)bounds.Width / bounds.Height;
            int width;
            int height;
            if (targetAspect > sourceAspect)
            {
                height = bounds.Height;
                width = (int)Math.Round(height * sourceAspect);
            }
            else
            {
                width = bounds.Width;
                height = (int)Math.Round(width / sourceAspect);
            }
            return new Rectangle(
                bounds.X + (bounds.Width - width) / 2,
                bounds.Y + (bounds.Height - height) / 2,
                Math.Max(1, width),
                Math.Max(1, height));
        }
    }

    internal sealed class StatusIndicator : Control
    {
        private Color _color = Color.FromArgb(167, 177, 174);
        private string _text = "Waiting for USB";

        internal StatusIndicator()
        {
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer, true);
            AccessibleRole = AccessibleRole.StatusBar;
            AccessibleName = "Connection status";
            Font = new Font("Segoe UI", 9.0f, FontStyle.Bold);
            ForeColor = Color.FromArgb(243, 240, 233);
            Height = 28;
        }

        internal void SetStatus(string text, Color color)
        {
            _text = text ?? "Waiting for USB";
            _color = color;
            AccessibleDescription = _text;
            Invalidate();
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            using (SolidBrush dot = new SolidBrush(_color))
            using (SolidBrush text = new SolidBrush(ForeColor))
            {
                e.Graphics.FillEllipse(dot, new Rectangle(3, 8, 11, 11));
                e.Graphics.DrawString(_text, Font, text, new PointF(22, 4));
            }
        }
    }

    internal sealed class MainForm : Form
    {
        private static readonly Color Chassis = Color.FromArgb(35, 41, 45);
        private static readonly Color Inset = Color.FromArgb(48, 55, 59);
        private static readonly Color Putty = Color.FromArgb(232, 225, 211);
        private static readonly Color Muted = Color.FromArgb(167, 177, 174);
        private static readonly Color Orange = Color.FromArgb(240, 138, 50);
        private static readonly Color Amber = Color.FromArgb(228, 179, 78);
        private static readonly Color Green = Color.FromArgb(114, 190, 123);
        private static readonly Color Red = Color.FromArgb(224, 107, 100);
        private static readonly Color ErrorText = Color.FromArgb(255, 190, 184);

        private readonly string _root;
        private readonly EngineClient _engine;
        private readonly StatusIndicator _statusIndicator;
        private readonly SignalPathControl _signalPath;
        private LivePreviewControl _previewControl;
        private Label _previewStatusLabel;
        private Label _previewDiagnosticLabel;
        private System.Windows.Forms.Timer _previewTimer;
        private PreviewReader _previewReader;
        private Label _deviceValue;
        private Label _sourceValue;
        private Label _outputValue;
        private Label _transportValue;
        private Label _formatValue;
        private Label _sessionValue;
        private readonly Label _decodedValue;
        private readonly Label _droppedValue;
        private readonly Label _messageLabel;
        private readonly Button _startButton;
        private readonly Button _stopButton;
        private readonly Button _refreshButton;
        private readonly System.Windows.Forms.Timer _pollTimer;
        private NotifyIcon _notifyIcon;
        private ContextMenuStrip _trayMenu;
        private ToolStripMenuItem _trayStatusItem;
        private ToolStripMenuItem _trayShowItem;
        private ToolStripMenuItem _trayStartStopItem;
        private ToolStripMenuItem _trayOptionsItem;
        private ToolStripMenuItem _trayExitItem;
        private Icon _trayIcon;
        private bool _trayResourcesDisposed;
        private bool _hiddenInTray;
        private bool _firstMinimizeBalloonShown;
        private bool _minimizeToTray = true;
        private bool _showPreview = true;
        private bool _statusQueryActive;
        private bool _statusPollRerunPending;
        private int _statusPollGeneration;
        private bool _closing;
        private bool _closePending;
        private bool _allowClose;
        private bool _shutdownBlocked;
        private bool _cleanupFailureRemembered;
        private string _cleanupFailureReason = "";
        private bool _shutdownPromptOpen;
        private bool _stoppedEventApplied;
        private bool _terminalEventPending;
        private bool _terminalCleanupConfirmed;
        private bool _awaitingSafeStatusCheck;
        private bool _processExitObserved;
        private bool _safeStatusConfirmed;
        private bool _statusCheckRequiredForStart = true;
        private bool _connected;
        private bool _running;
        private string _state = "disconnected";
        private int _decoded;
        private int _dropped;

        internal MainForm(string root)
        {
            _root = root;
            _engine = new EngineClient(root);
            _engine.EventReceived += OnEngineEvent;
            Text = "VideoCam — USB camera bridge";
            StartPosition = FormStartPosition.CenterScreen;
            MinimumSize = new Size(760, 788);
            ClientSize = new Size(860, 808);
            BackColor = Chassis;
            ForeColor = Putty;
            Font = new Font("Segoe UI", 9.0f, FontStyle.Regular);
            AutoScaleMode = AutoScaleMode.Dpi;
            KeyPreview = true;
            FormClosing += OnFormClosing;
            KeyDown += OnKeyDown;
            Resize += OnResize;

            TableLayoutPanel shell = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                BackColor = Chassis,
                Padding = new Padding(26, 22, 26, 18),
                ColumnCount = 1,
                RowCount = 8
            };
            shell.RowStyles.Add(new RowStyle(SizeType.Absolute, 50));
            shell.RowStyles.Add(new RowStyle(SizeType.Absolute, 28));
            shell.RowStyles.Add(new RowStyle(SizeType.Absolute, 150));
            shell.RowStyles.Add(new RowStyle(SizeType.Absolute, 208));
            shell.RowStyles.Add(new RowStyle(SizeType.Absolute, 132));
            shell.RowStyles.Add(new RowStyle(SizeType.Absolute, 56));
            shell.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            shell.RowStyles.Add(new RowStyle(SizeType.Absolute, 26));
            Controls.Add(shell);

            Panel header = new Panel { Dock = DockStyle.Fill, BackColor = Chassis };
            Label title = TextLabel("VIDEOCAM  /  USB CAMERA BRIDGE", 13, FontStyle.Bold, Putty);
            title.Location = new Point(0, 0);
            title.AutoSize = true;
            title.TabIndex = 0;
            header.Controls.Add(title);
            Label subtitle = TextLabel("A calm, direct path from the OnePlus Pad front camera to your PC.", 9, FontStyle.Regular, Muted);
            subtitle.Location = new Point(1, 25);
            subtitle.AutoSize = true;
            header.Controls.Add(subtitle);
            Panel statusRail = new Panel { Dock = DockStyle.Right, Width = 300, BackColor = Chassis };
            _statusIndicator = new StatusIndicator { Dock = DockStyle.Left, Width = 150, TabIndex = 1 };
            statusRail.Controls.Add(_statusIndicator);
            _refreshButton = ActionButton("Refresh", Chassis, Muted, 5);
            _refreshButton.Dock = DockStyle.Right;
            _refreshButton.Width = 98;
            _refreshButton.Margin = new Padding(0);
            _refreshButton.FlatAppearance.BorderColor = Color.FromArgb(92, 103, 103);
            _refreshButton.Click += OnRefreshClicked;
            _refreshButton.AccessibleName = "Refresh device status";
            statusRail.Controls.Add(_refreshButton);
            header.Controls.Add(statusRail);
            shell.Controls.Add(header, 0, 0);

            Panel context = new Panel { Dock = DockStyle.Fill, BackColor = Chassis };
            Label contextLabel = TextLabel("OPERATE  /  USB DEBUGGING", 8, FontStyle.Bold, Amber);
            contextLabel.Location = new Point(0, 2);
            contextLabel.AutoSize = true;
            context.Controls.Add(contextLabel);
            shell.Controls.Add(context, 0, 1);

            _signalPath = new SignalPathControl { Dock = DockStyle.Fill, TabIndex = 2 };
            shell.Controls.Add(_signalPath, 0, 2);

            TableLayoutPanel previewSection = BuildPreviewSection();
            shell.Controls.Add(previewSection, 0, 3);

            TableLayoutPanel details = BuildDetails();
            shell.Controls.Add(details, 0, 4);

            FlowLayoutPanel actions = new FlowLayoutPanel
            {
                Dock = DockStyle.Fill,
                BackColor = Chassis,
                FlowDirection = FlowDirection.RightToLeft,
                WrapContents = false,
                Padding = new Padding(0, 8, 0, 0)
            };
            _startButton = ActionButton("Start camera", Orange, Chassis, 3);
            _startButton.Click += OnStartClicked;
            _startButton.EnabledChanged += OnActionButtonEnabledChanged;
            _startButton.AccessibleName = "Start camera bridge";
            _stopButton = ActionButton("Stop", Inset, Putty, 4);
            _stopButton.Click += OnStopClicked;
            _stopButton.EnabledChanged += OnActionButtonEnabledChanged;
            _stopButton.AccessibleName = "Stop camera bridge";
            actions.Controls.Add(_stopButton);
            actions.Controls.Add(_startButton);
            shell.Controls.Add(actions, 0, 5);

            Panel messagePanel = new Panel { Dock = DockStyle.Fill, BackColor = Inset, Padding = new Padding(14, 9, 14, 8) };
            _messageLabel = TextLabel("Connect the tablet with USB debugging enabled, then select Start camera.", 9, FontStyle.Regular, Muted);
            _messageLabel.Dock = DockStyle.Fill;
            _messageLabel.AutoEllipsis = true;
            _messageLabel.TabIndex = 6;
            messagePanel.Controls.Add(_messageLabel);
            shell.Controls.Add(messagePanel, 0, 6);

            TableLayoutPanel footer = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, BackColor = Chassis };
            footer.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            footer.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            Label keyboard = TextLabel("Enter  Start / Stop     Ctrl+R  Refresh", 8, FontStyle.Regular, Muted);
            keyboard.Dock = DockStyle.Fill;
            keyboard.TextAlign = ContentAlignment.MiddleLeft;
            footer.Controls.Add(keyboard, 0, 0);
            Panel metrics = new Panel { Dock = DockStyle.Fill };
            _decodedValue = TechnicalLabel("Decoded  0");
            _decodedValue.Dock = DockStyle.Left;
            _decodedValue.Width = 120;
            _droppedValue = TechnicalLabel("Dropped  0");
            _droppedValue.Dock = DockStyle.Right;
            _droppedValue.Width = 110;
            _droppedValue.TextAlign = ContentAlignment.MiddleRight;
            metrics.Controls.Add(_decodedValue);
            metrics.Controls.Add(_droppedValue);
            footer.Controls.Add(metrics, 1, 0);
            shell.Controls.Add(footer, 0, 7);

            InitializeTray();
            _pollTimer = new System.Windows.Forms.Timer { Interval = 1600 };
            _pollTimer.Tick += OnPollTick;
            _pollTimer.Start();
            _statusIndicator.SetStatus("WAITING FOR USB", Muted);
            _signalPath.SetState(false, "Waiting for USB");
            _sessionValue.Text = "Idle";
            SetStartButtonEnabled(false);
            _stopButton.Enabled = false;
            BeginStatusPoll();
        }

        private void InitializeTray()
        {
            _trayMenu = new ContextMenuStrip
            {
                BackColor = Inset,
                ForeColor = Putty,
                ShowImageMargin = false,
                ShowCheckMargin = false,
                AccessibleName = "VideoCam notification area menu"
            };
            _trayStatusItem = new ToolStripMenuItem("Status: waiting for USB")
            {
                Enabled = false,
                AccessibleName = "VideoCam status"
            };
            _trayShowItem = new ToolStripMenuItem("Show VideoCam")
            {
                AccessibleName = "Show VideoCam"
            };
            _trayStartStopItem = new ToolStripMenuItem("Start camera")
            {
                AccessibleName = "Start or stop camera"
            };
            _trayOptionsItem = new ToolStripMenuItem("Options…")
            {
                AccessibleName = "VideoCam options"
            };
            _trayExitItem = new ToolStripMenuItem("Exit")
            {
                AccessibleName = "Exit VideoCam"
            };

            _trayShowItem.Click += OnTrayShowClicked;
            _trayStartStopItem.Click += OnTrayStartStopClicked;
            _trayOptionsItem.Click += OnTrayOptionsClicked;
            _trayExitItem.Click += OnTrayExitClicked;
            _trayMenu.Opening += OnTrayMenuOpening;
            _trayMenu.Items.Add(_trayStatusItem);
            _trayMenu.Items.Add(new ToolStripSeparator());
            _trayMenu.Items.Add(_trayShowItem);
            _trayMenu.Items.Add(_trayStartStopItem);
            _trayMenu.Items.Add(_trayOptionsItem);
            _trayMenu.Items.Add(new ToolStripSeparator());
            _trayMenu.Items.Add(_trayExitItem);

            _trayIcon = CreateTrayIcon();
            _notifyIcon = new NotifyIcon
            {
                Icon = _trayIcon,
                Text = "VideoCam - minimize hides; camera active; double-click restores",
                Visible = true,
                ContextMenuStrip = _trayMenu
            };
            _notifyIcon.DoubleClick += OnTrayDoubleClick;
            RefreshTrayMenu();
        }

        private static Icon CreateTrayIcon()
        {
            Bitmap bitmap = new Bitmap(32, 32);
            try
            {
                using (Graphics graphics = Graphics.FromImage(bitmap))
                using (SolidBrush body = new SolidBrush(ChassisColor()))
                using (SolidBrush lens = new SolidBrush(OrangeColor()))
                using (Pen outline = new Pen(Color.FromArgb(248, 236, 215), 2.0f))
                {
                    graphics.SmoothingMode = SmoothingMode.AntiAlias;
                    graphics.Clear(Color.Transparent);
                    graphics.FillRectangle(body, new Rectangle(4, 8, 24, 16));
                    graphics.DrawRectangle(outline, new Rectangle(4, 8, 23, 15));
                    graphics.FillEllipse(lens, new Rectangle(10, 11, 12, 12));
                    graphics.FillEllipse(Brushes.White, new Rectangle(14, 15, 4, 4));
                    graphics.FillRectangle(lens, new Rectangle(25, 12, 4, 8));
                }

                IntPtr iconHandle = bitmap.GetHicon();
                try
                {
                    using (Icon source = Icon.FromHandle(iconHandle))
                    {
                        return (Icon)source.Clone();
                    }
                }
                finally
                {
                    DestroyIcon(iconHandle);
                }
            }
            finally
            {
                bitmap.Dispose();
            }
        }

        private static Color ChassisColor()
        {
            return Color.FromArgb(35, 41, 45);
        }

        private static Color OrangeColor()
        {
            return Color.FromArgb(240, 138, 50);
        }

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool DestroyIcon(IntPtr iconHandle);

        private TableLayoutPanel BuildPreviewSection()
        {
            TableLayoutPanel section = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                BackColor = Chassis,
                ColumnCount = 2,
                RowCount = 1,
                Padding = new Padding(0, 5, 0, 5)
            };
            section.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 338));
            section.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            section.RowStyles.Add(new RowStyle(SizeType.Percent, 100));

            Panel frame = new Panel
            {
                Dock = DockStyle.Fill,
                BackColor = Putty,
                Padding = new Padding(9),
                AccessibleName = "Live preview well"
            };
            _previewControl = new LivePreviewControl { Dock = DockStyle.Fill };
            _previewControl.SetPlaceholder("Preview is optional\nand stays local to this PC.");
            frame.Controls.Add(_previewControl);
            section.Controls.Add(frame, 0, 0);

            Panel copy = new Panel
            {
                Dock = DockStyle.Fill,
                BackColor = Inset,
                Padding = new Padding(18, 12, 18, 10),
                AccessibleName = "Live preview status"
            };
            Label heading = TextLabel("LIVE PREVIEW", 8, FontStyle.Bold, Amber);
            heading.Dock = DockStyle.Top;
            heading.Height = 22;
            copy.Controls.Add(heading);
            _previewStatusLabel = TechnicalLabel("Optional · local only");
            _previewStatusLabel.Dock = DockStyle.Top;
            _previewStatusLabel.Height = 34;
            _previewStatusLabel.ForeColor = Muted;
            _previewStatusLabel.AccessibleName = "Preview status";
            copy.Controls.Add(_previewStatusLabel);
            _previewDiagnosticLabel = TextLabel(
                "The preview stays on this PC and samples four frames per second.\n" +
                "It does not create another camera stream or change the OBS path.",
                8,
                FontStyle.Regular,
                Muted);
            _previewDiagnosticLabel.Dock = DockStyle.Fill;
            _previewDiagnosticLabel.AutoSize = false;
            _previewDiagnosticLabel.TextAlign = ContentAlignment.TopLeft;
            _previewDiagnosticLabel.AutoEllipsis = true;
            _previewDiagnosticLabel.AccessibleName = "Preview diagnostics";
            copy.Controls.Add(_previewDiagnosticLabel);
            copy.Controls.SetChildIndex(heading, 0);
            copy.Controls.SetChildIndex(_previewStatusLabel, 1);
            copy.Controls.SetChildIndex(_previewDiagnosticLabel, 2);
            section.Controls.Add(copy, 1, 0);

            _previewTimer = new System.Windows.Forms.Timer { Interval = 250 };
            _previewTimer.Tick += OnPreviewTick;
            return section;
        }

        private TableLayoutPanel BuildDetails()
        {
            TableLayoutPanel table = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                BackColor = Inset,
                ColumnCount = 3,
                RowCount = 2,
                Padding = new Padding(16, 10, 16, 2)
            };
            table.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 33.33f));
            table.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 33.33f));
            table.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 33.34f));
            table.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
            table.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
            _deviceValue = AddDetail(table, 0, 0, "DEVICE", "OnePlus Pad OPD2203");
            _sourceValue = AddDetail(table, 1, 0, "SOURCE CAMERA", "Front camera (Camera2)");
            _outputValue = AddDetail(table, 2, 0, "OUTPUT CAMERA", "OBS Virtual Camera");
            _transportValue = AddDetail(table, 0, 1, "TRANSPORT", "USB / ADB");
            _formatValue = AddDetail(table, 1, 1, "FORMAT", "1920×1080  ·  30 fps  ·  H.264");
            _sessionValue = AddDetail(table, 2, 1, "SESSION", "Idle");
            return table;
        }

        private Label AddDetail(TableLayoutPanel table, int column, int row, string heading, string value)
        {
            Panel cell = new Panel { Dock = DockStyle.Fill, BackColor = Inset, Padding = new Padding(0, 0, 16, 7) };
            Label title = TextLabel(heading, 7, FontStyle.Bold, Amber);
            title.Dock = DockStyle.Top;
            title.Height = 18;
            cell.Controls.Add(title);
            Label content = TechnicalLabel(value);
            content.Dock = DockStyle.Fill;
            content.AutoEllipsis = true;
            content.AccessibleName = heading;
            cell.Controls.Add(content);
            table.Controls.Add(cell, column, row);
            return content;
        }

        private static Label TextLabel(string text, float size, FontStyle style, Color color)
        {
            return new Label
            {
                Text = text,
                Font = new Font("Segoe UI", size, style),
                ForeColor = color,
                BackColor = Color.Transparent,
                AutoSize = true,
                UseCompatibleTextRendering = true
            };
        }

        private static Label TechnicalLabel(string text)
        {
            return new Label
            {
                Text = text,
                Font = new Font("Consolas", 9.0f, FontStyle.Regular),
                ForeColor = Putty,
                BackColor = Color.Transparent,
                AutoSize = false,
                UseCompatibleTextRendering = true,
                TextAlign = ContentAlignment.MiddleLeft
            };
        }

        private static Button ActionButton(string text, Color back, Color fore, int tabIndex)
        {
            Button button = new Button
            {
                Text = text,
                Width = text == "Refresh" ? 98 : 132,
                Height = 36,
                FlatStyle = FlatStyle.Flat,
                BackColor = back,
                ForeColor = fore,
                Font = new Font("Segoe UI", 9.0f, FontStyle.Bold),
                TabIndex = tabIndex,
                UseVisualStyleBackColor = false,
                Margin = new Padding(0, 0, 10, 0)
            };
            button.FlatAppearance.BorderSize = 1;
            button.FlatAppearance.BorderColor = back == Chassis ? Color.FromArgb(92, 103, 103) : back;
            button.Cursor = Cursors.Hand;
            return button;
        }

        private void OnTrayMenuOpening(object sender, CancelEventArgs args)
        {
            RefreshTrayMenu();
        }

        private void OnActionButtonEnabledChanged(object sender, EventArgs args)
        {
            RefreshTrayMenu();
        }

        private void OnTrayShowClicked(object sender, EventArgs args)
        {
            RunOnUiThread(ShowFromTray);
        }

        private void OnTrayDoubleClick(object sender, EventArgs args)
        {
            RunOnUiThread(ShowFromTray);
        }

        private void OnTrayStartStopClicked(object sender, EventArgs args)
        {
            RunOnUiThread(delegate
            {
                if (TrayState.IsStopMode(_running, _engine.IsRunning))
                {
                    if (_stopButton.Enabled)
                    {
                        OnStopClicked(_stopButton, EventArgs.Empty);
                    }
                }
                else if (_startButton.Enabled)
                {
                    OnStartClicked(_startButton, EventArgs.Empty);
                }
            });
        }

        private void OnTrayOptionsClicked(object sender, EventArgs args)
        {
            RunOnUiThread(delegate
            {
                ShowFromTray();
                ShowOptionsDialog();
            });
        }

        private void OnTrayExitClicked(object sender, EventArgs args)
        {
            RunOnUiThread(delegate
            {
                // Close() deliberately enters the same FormClosing cleanup state
                // machine as the window X. It must not bypass verification.
                Close();
            });
        }

        private void RunOnUiThread(MethodInvoker action)
        {
            if (_closing || IsDisposed || action == null) return;
            if (!InvokeRequired)
            {
                action();
                return;
            }
            try { BeginInvoke(action); }
            catch (InvalidOperationException) { }
        }

        private bool IsCameraSessionActive()
        {
            return TrayState.IsStopMode(_running, _engine.IsRunning);
        }

        private string TrayStatusText()
        {
            if (_closePending && _shutdownBlocked) return "cleanup needed";
            if (_closePending || string.Equals(_state, "stopping", StringComparison.OrdinalIgnoreCase)) return "stopping";
            if (string.Equals(_state, "error", StringComparison.OrdinalIgnoreCase)) return "action needed";
            if (string.Equals(_state, "streaming", StringComparison.OrdinalIgnoreCase)) return "streaming";
            if (IsCameraSessionActive()) return string.IsNullOrEmpty(_state) ? "starting" : _state.Replace('_', ' ');
            if (_startButton != null && _startButton.Enabled && _connected) return "ready - click Start camera";
            return _connected ? "connected" : "waiting for USB";
        }

        private void RefreshTrayMenu()
        {
            if (_trayMenu == null || _trayStatusItem == null || _trayStartStopItem == null) return;
            _trayStatusItem.Text = "Status: " + TrayStatusText();
            bool active = TrayState.IsStopMode(_running, _engine.IsRunning);
            _trayStartStopItem.Text = TrayState.ActionText(active);
            _trayStartStopItem.Enabled = TrayState.ActionEnabled(active, _startButton.Enabled, _stopButton.Enabled);
            _trayStartStopItem.AccessibleDescription = _trayStartStopItem.Enabled
                ? (active ? "Stop the camera bridge" : "Start the camera bridge")
                : "Unavailable until the tablet status is verified";
            _trayShowItem.Enabled = !_closing;
            _trayOptionsItem.Enabled = !_closing && !_closePending;
            _trayExitItem.Enabled = !_closing;
        }

        private void ShowFromTray()
        {
            if (_closing || IsDisposed) return;
            _hiddenInTray = false;
            ShowInTaskbar = true;
            if (WindowState == FormWindowState.Minimized)
            {
                WindowState = FormWindowState.Normal;
            }
            Show();
            Activate();
            BringToFront();
            StartPreviewTimer();
        }

        private void HideToTray()
        {
            if (!TrayState.ShouldHideOnMinimize(_minimizeToTray, _closing, _hiddenInTray)) return;
            _hiddenInTray = true;
            StopPreviewTimer();
            if (WindowState == FormWindowState.Minimized)
            {
                WindowState = FormWindowState.Normal;
            }
            ShowInTaskbar = false;
            Hide();
            if (!_firstMinimizeBalloonShown && _notifyIcon != null)
            {
                _firstMinimizeBalloonShown = true;
                _notifyIcon.ShowBalloonTip(
                    1800,
                    "VideoCam is in the notification area",
                    "The camera stays active. Double-click the VideoCam icon to restore this window.",
                    ToolTipIcon.Info);
            }
        }

        private void OnResize(object sender, EventArgs args)
        {
            if (WindowState == FormWindowState.Minimized)
            {
                HideToTray();
            }
            else if (!_hiddenInTray)
            {
                StartPreviewTimer();
            }
        }

        private void ShowOptionsDialog()
        {
            using (Form dialog = new Form())
            using (TableLayoutPanel layout = new TableLayoutPanel())
            using (FlowLayoutPanel buttons = new FlowLayoutPanel())
            {
                dialog.Text = "VideoCam options";
                dialog.StartPosition = FormStartPosition.CenterParent;
                dialog.FormBorderStyle = FormBorderStyle.FixedDialog;
                dialog.MinimizeBox = false;
                dialog.MaximizeBox = false;
                dialog.ShowInTaskbar = false;
                dialog.AutoScaleMode = AutoScaleMode.Dpi;
                dialog.BackColor = Chassis;
                dialog.ForeColor = Putty;
                dialog.ClientSize = new Size(470, 230);
                dialog.Padding = new Padding(18, 16, 18, 14);

                Label heading = TextLabel("OPTIONS", 10, FontStyle.Bold, Putty);
                heading.Dock = DockStyle.Fill;
                heading.AccessibleRole = AccessibleRole.StaticText;
                CheckBox minimize = new CheckBox
                {
                    Text = "Minimize to notification area",
                    Checked = _minimizeToTray,
                    AutoSize = true,
                    ForeColor = Putty,
                    BackColor = Chassis,
                    AccessibleName = "Minimize to notification area",
                    AccessibleDescription = "Hide the window in the notification area when minimized. The camera session stays active."
                };
                CheckBox showPreview = new CheckBox
                {
                    Text = "Show live preview (320×180, 4 fps)",
                    Checked = _showPreview,
                    Enabled = !_running && !_engine.IsRunning,
                    AutoSize = true,
                    ForeColor = Putty,
                    BackColor = Chassis,
                    AccessibleName = "Show live preview",
                    AccessibleDescription = "Show a small local preview. This option can change only while the camera is idle and applies on the next Start."
                };
                Label explanation = TextLabel(
                    "Minimize hides this window but keeps the camera bridge active. The preview is local-only and samples four frames per second. " +
                    "Changes to preview apply on the next Start.",
                    8,
                    FontStyle.Regular,
                    Muted);
                explanation.Dock = DockStyle.Fill;
                explanation.AutoEllipsis = true;
                explanation.Padding = new Padding(0, 4, 0, 4);

                Button ok = ActionButton("Apply", Orange, Chassis, 0);
                ok.Width = 92;
                ok.DialogResult = DialogResult.OK;
                ok.AccessibleName = "Apply options";
                Button cancel = ActionButton("Cancel", Inset, Putty, 1);
                cancel.Width = 92;
                cancel.DialogResult = DialogResult.Cancel;
                cancel.AccessibleName = "Cancel options";
                buttons.Dock = DockStyle.Fill;
                buttons.FlowDirection = FlowDirection.RightToLeft;
                buttons.WrapContents = false;
                buttons.Controls.Add(cancel);
                buttons.Controls.Add(ok);

                layout.Dock = DockStyle.Fill;
                layout.BackColor = Chassis;
                layout.ColumnCount = 1;
                layout.RowCount = 5;
                layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 26));
                layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 28));
                layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 28));
                layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 40));
                layout.Controls.Add(heading, 0, 0);
                layout.Controls.Add(minimize, 0, 1);
                layout.Controls.Add(showPreview, 0, 2);
                layout.Controls.Add(explanation, 0, 3);
                layout.Controls.Add(buttons, 0, 4);
                dialog.Controls.Add(layout);
                dialog.AcceptButton = ok;
                dialog.CancelButton = cancel;

                if (dialog.ShowDialog(this) == DialogResult.OK)
                {
                    _minimizeToTray = minimize.Checked;
                    if (!_running && !_engine.IsRunning)
                    {
                        _showPreview = showPreview.Checked;
                        if (!_showPreview)
                        {
                            ResetPreview("Live preview disabled. It will stay off on the next Start.");
                        }
                        else
                        {
                            ResetPreview("Preview is optional\nand stays local to this PC.");
                        }
                    }
                    RefreshTrayMenu();
                }
            }
        }

        private void OnStartClicked(object sender, EventArgs args)
        {
            if (CleanupFailureRemembered())
            {
                ApplyError("A previous cleanup attempt was not confirmed. Reconnect the tablet and run Stop-VideoCam.cmd before starting another camera session.");
                return;
            }
            try
            {
                _decoded = 0;
                _dropped = 0;
                _statusPollGeneration++;
                _stoppedEventApplied = false;
                _terminalEventPending = false;
                _terminalCleanupConfirmed = false;
                _awaitingSafeStatusCheck = false;
                _processExitObserved = false;
                _safeStatusConfirmed = false;
                _statusCheckRequiredForStart = true;
                _running = true;
                ApplyUiState("connecting", false, Amber, "Connecting to the tablet over USB…");
                ResetPreview(_showPreview
                    ? "Waiting for the camera stream…"
                    : "Live preview is disabled. The OBS camera path remains unchanged.");
                _engine.Start(_showPreview);
                SetStartButtonEnabled(false);
                _stopButton.Enabled = true;
            }
            catch (Exception ex)
            {
                _running = false;
                ApplyError("Start failed. " + JsonProtocol.SanitizeMessage(ex.Message));
            }
        }

        private void OnStopClicked(object sender, EventArgs args)
        {
            _running = true;
            _stoppedEventApplied = false;
            _terminalEventPending = false;
            _terminalCleanupConfirmed = false;
            _processExitObserved = false;
            _safeStatusConfirmed = false;
            _statusCheckRequiredForStart = true;
            SetStartButtonEnabled(false);
            _stopButton.Enabled = false;
            _statusIndicator.SetStatus("STOPPING", Amber);
            _signalPath.SetState(false, "Stopping");
            _sessionValue.Text = "Stopping";
            _messageLabel.Text = "Stopping the camera bridge and cleaning up its USB mapping…";
            _messageLabel.ForeColor = Amber;
            _engine.Stop();
        }

        private void OnRefreshClicked(object sender, EventArgs args)
        {
            BeginStatusPoll();
        }

        private void OnPollTick(object sender, EventArgs args)
        {
            BeginStatusPoll();
        }

        private void OnPreviewTick(object sender, EventArgs args)
        {
            if (_closing || _hiddenInTray || !Visible || !_showPreview)
            {
                StopPreviewTimer();
                return;
            }
            if (_previewReader == null)
            {
                StopPreviewTimer();
                return;
            }
            _previewControl.RefreshPreview();
            _previewStatusLabel.Text = _previewReader.Status;
            _previewStatusLabel.ForeColor = _previewReader.HasFrame ? Green : Amber;
            if (_previewReader.HasFrame)
            {
                _previewDiagnosticLabel.Text = "Local-only preview · 320×180 · 4 fps\n" +
                    "The OBS Virtual Camera path is unchanged.";
            }
        }

        private void StartPreviewTimer()
        {
            if (_previewTimer == null || _closing || _hiddenInTray || !Visible || !_showPreview || _previewReader == null)
            {
                return;
            }
            if (!_previewTimer.Enabled)
            {
                _previewTimer.Start();
            }
        }

        private void StopPreviewTimer()
        {
            if (_previewTimer != null)
            {
                _previewTimer.Stop();
            }
        }

        private void ResetPreview(string placeholder)
        {
            StopPreviewTimer();
            if (_previewControl != null)
            {
                _previewControl.SetReader(null);
                _previewControl.SetPlaceholder(placeholder);
            }
            if (_previewReader != null)
            {
                _previewReader.Dispose();
                _previewReader = null;
            }
            if (_previewStatusLabel != null)
            {
                _previewStatusLabel.Text = _showPreview ? "Waiting for camera stream" : "Disabled · local preview off";
                _previewStatusLabel.ForeColor = Muted;
            }
            if (_previewDiagnosticLabel != null)
            {
                _previewDiagnosticLabel.Text = _showPreview
                    ? "The preview starts after the camera engine publishes its local channel.\n" +
                      "It does not create another camera stream or change the OBS path."
                    : "Enable the preview in Options before the next Start.\n" +
                      "The OBS Virtual Camera path remains unchanged.";
            }
        }

        private void ApplyPreviewReady(PreviewDescriptor descriptor)
        {
            if (!_showPreview || descriptor == null)
            {
                return;
            }
            try
            {
                ResetPreview("Waiting for the first\ncomplete preview frame…");
                _previewReader = new PreviewReader(descriptor);
                _previewControl.SetReader(_previewReader);
                _previewStatusLabel.Text = "Preview channel connected…";
                _previewStatusLabel.ForeColor = Amber;
                _previewDiagnosticLabel.Text = "Local-only preview · 320×180 · 4 fps\n" +
                    "The OBS Virtual Camera path is unchanged.";
                StartPreviewTimer();
            }
            catch (Exception)
            {
                ResetPreview("Preview is unavailable.\nThe OBS camera remains active.");
                _previewStatusLabel.Text = "Unavailable · camera still active";
                _previewStatusLabel.ForeColor = Amber;
            }
        }

        private void ApplyPreviewUnavailable(string message)
        {
            string safe = JsonProtocol.SanitizeMessage(message);
            ResetPreview("Preview is unavailable.\nThe OBS camera remains active.");
            _previewStatusLabel.Text = "Unavailable · camera still active";
            _previewStatusLabel.ForeColor = Amber;
            _previewDiagnosticLabel.Text = safe + "\nThe OBS Virtual Camera path is unchanged.";
        }

        private void BeginStatusPoll()
        {
            if (_closing || _running || _engine.IsRunning) return;
            if (_statusQueryActive)
            {
                if (_closePending && _awaitingSafeStatusCheck)
                {
                    _statusPollRerunPending = true;
                }
                return;
            }
            int generation = _statusPollGeneration;
            _statusQueryActive = true;
            ThreadPool.QueueUserWorkItem(delegate(object ignored)
            {
                EngineStatus result = null;
                string error = "";
                try { result = _engine.QueryStatus(); }
                catch (Exception ex) { error = JsonProtocol.SanitizeMessage(ex.Message); }
                if (_closing)
                {
                    _statusQueryActive = false;
                    _statusPollRerunPending = false;
                    return;
                }
                try
                {
                    BeginInvoke((MethodInvoker)delegate
                    {
                        _statusQueryActive = false;
                        bool rerunRequired = _statusPollRerunPending;
                        _statusPollRerunPending = false;
                        if (!StatusPollGate.CanApply(generation, _statusPollGeneration, _running, _engine.IsRunning))
                        {
                            if (StatusPollGate.ShouldRerunFinalCheck(
                                rerunRequired,
                                _closePending,
                                _awaitingSafeStatusCheck,
                                _closing))
                            {
                                BeginStatusPoll();
                            }
                            return;
                        }
                        if (result != null)
                        {
                            ApplyStatus(result);
                        }
                        else if (!_running)
                        {
                            ApplyStatusCheckFailure("Status check unavailable. " + error);
                        }
                    });
                }
                catch (InvalidOperationException)
                {
                    _statusQueryActive = false;
                    _statusPollRerunPending = false;
                }
            });
        }

        private void OnEngineEvent(EngineEvent value)
        {
            if (_closing) return;
            try
            {
                BeginInvoke((MethodInvoker)delegate { ApplyEvent(value); });
            }
            catch (InvalidOperationException) { }
        }

        private void ApplyEvent(EngineEvent value)
        {
            if (value == null) return;
            if (value.PreviewReady)
            {
                ApplyPreviewReady(value.Preview);
                return;
            }
            if (value.PreviewUnavailable)
            {
                ApplyPreviewUnavailable(value.PreviewMessage);
                return;
            }
            if (value.Decoded >= 0) _decoded = value.Decoded;
            if (value.Dropped >= 0) _dropped = value.Dropped;
            _decodedValue.Text = "Decoded  " + _decoded.ToString();
            _droppedValue.Text = "Dropped  " + _dropped.ToString();
            if (string.Equals(value.State, "stats", StringComparison.OrdinalIgnoreCase) || string.IsNullOrEmpty(value.State))
            {
                return;
            }
            if (value.ProcessExited)
            {
                ResetPreview("Preview ended with the camera engine.\nThe OBS camera path is being verified.");
                _running = false;
                _processExitObserved = true;
                _statusPollGeneration++;
                _statusCheckRequiredForStart = true;
                _safeStatusConfirmed = false;
                _terminalEventPending = value.TerminalEventReceived && !_stoppedEventApplied;
                SetStartButtonEnabled(false);
                _stopButton.Enabled = false;
                _sessionValue.Text = "Verifying";
                _statusIndicator.SetStatus("VERIFYING", Amber);
                _signalPath.SetState(false, "Verifying cleanup");
                _messageLabel.Text = value.TerminalEventReceived && _stoppedEventApplied
                    ? "The camera engine exited. Verifying its final cleanup state…"
                    : value.TerminalEventReceived
                        ? "The camera engine exited. Applying its cleanup event before re-enabling Start…"
                        : "The camera engine exited without an applied terminal cleanup event. Verifying its final state…";
                _messageLabel.ForeColor = Amber;
                if (_closePending && !_terminalEventPending && _stoppedEventApplied && _terminalCleanupConfirmed)
                {
                    CompleteConfirmedShutdown();
                    return;
                }
                _awaitingSafeStatusCheck = true;
                BeginStatusPoll();
                return;
            }
            if (string.Equals(value.State, "error", StringComparison.OrdinalIgnoreCase))
            {
                if (IsCleanupFailureCode(value.ErrorCode))
                {
                    RememberCleanupFailure(value.ErrorMessage);
                }
                bool processRunning = _engine.IsRunning;
                string detail = (string.IsNullOrEmpty(value.ErrorCode) ? "Engine error" : value.ErrorCode) + ": " + value.ErrorMessage;
                _state = "error";
                _statusIndicator.SetStatus("ACTION NEEDED", Red);
                _signalPath.SetState(false, "Action needed");
                _sessionValue.Text = "Error";
                _messageLabel.Text = JsonProtocol.SanitizeMessage(detail);
                _messageLabel.ForeColor = ErrorText;
                if (processRunning || _closePending)
                {
                    _running = processRunning;
                    SetStartButtonEnabled(false);
                    _stopButton.Enabled = processRunning && !_closePending;
                }
                else
                {
                    _running = false;
                    SetStartButtonEnabled(false);
                    _stopButton.Enabled = false;
                }
                if (_closePending && IsCleanupFailureCode(value.ErrorCode))
                {
                    MarkShutdownBlocked(string.Equals(value.ErrorCode, "recovery_timeout", StringComparison.OrdinalIgnoreCase)
                        ? "The scoped cleanup command timed out before cleanup was confirmed."
                        : "Cleanup did not complete within the safe shutdown window.");
                }
                return;
            }
            if (string.Equals(value.State, "stopped", StringComparison.OrdinalIgnoreCase))
            {
                ResetPreview("Camera stopped. Preview is ready on the next Start.");
                _stoppedEventApplied = true;
                _terminalEventPending = false;
                _terminalCleanupConfirmed = value.CleanupKnown && !value.CleanupPending &&
                    value.ForwardRemoved && value.ProcessStopped;
                _awaitingSafeStatusCheck = true;
                _statusCheckRequiredForStart = true;
                _safeStatusConfirmed = false;
                _running = false;
                _stopButton.Enabled = false;
                SetStartButtonEnabled(false);
                _sessionValue.Text = _terminalCleanupConfirmed ? "Verifying" : "Recovery needed";
                if (!_terminalCleanupConfirmed)
                {
                    _statusIndicator.SetStatus("CLEANUP NEEDED", Red);
                    _signalPath.SetState(false, "Recovery needed");
                    _messageLabel.Text = "The camera stopped, but cleanup is incomplete. Reconnect the tablet and run Stop-VideoCam.cmd.";
                    _messageLabel.ForeColor = ErrorText;
                }
                else
                {
                    _statusIndicator.SetStatus("VERIFYING", Amber);
                    _signalPath.SetState(false, "Verifying cleanup");
                    _messageLabel.Text = "Camera bridge reported cleanup complete. Verifying the final session state…";
                    _messageLabel.ForeColor = Muted;
                }
                if (!_engine.IsRunning)
                {
                    BeginStatusPoll();
                }
                return;
            }
            if (string.Equals(value.State, "stopping", StringComparison.OrdinalIgnoreCase))
            {
                _running = true;
                SetStartButtonEnabled(false);
                _stopButton.Enabled = false;
                _statusIndicator.SetStatus("STOPPING", Amber);
                _signalPath.SetState(false, "Stopping");
                _sessionValue.Text = "Stopping";
                _messageLabel.Text = "Stopping the camera bridge and cleaning up its USB mapping…";
                _messageLabel.ForeColor = Amber;
                return;
            }
            bool connected = value.Connected || string.Equals(value.State, "connected", StringComparison.OrdinalIgnoreCase);
            Color color = string.Equals(value.State, "streaming", StringComparison.OrdinalIgnoreCase) ? Green : Amber;
            string message = string.Equals(value.State, "streaming", StringComparison.OrdinalIgnoreCase)
                ? "Streaming 1920×1080 at 30 fps to OBS Virtual Camera."
                : "Camera engine: " + value.State + ".";
            ApplyUiState(value.State, connected, color, message);
        }

        private void ApplyStatus(EngineStatus status)
        {
            if (status == null) return;
            _awaitingSafeStatusCheck = false;
            _connected = status.Connected;
            _state = status.State;
            if (status.Decoded > 0) _decoded = status.Decoded;
            if (status.Dropped > 0) _dropped = status.Dropped;
            _decodedValue.Text = "Decoded  " + _decoded.ToString();
            _droppedValue.Text = "Dropped  " + _dropped.ToString();
            bool safe = SessionSafety.IsSafeStatus(status);
            if (!safe)
            {
                _safeStatusConfirmed = false;
                _statusCheckRequiredForStart = true;
                _sessionValue.Text = "Recovery needed";
                SetStartButtonEnabled(false);
                _stopButton.Enabled = false;
                bool engineError = string.Equals(status.State, "error", StringComparison.OrdinalIgnoreCase);
                _statusIndicator.SetStatus(engineError ? "ACTION NEEDED" : "CLEANUP NEEDED", Red);
                _signalPath.SetState(false, engineError ? "Action needed" : "Recovery needed");
                _messageLabel.Text = engineError
                    ? (string.IsNullOrEmpty(status.ErrorMessage)
                        ? "The camera engine could not verify the tablet. Refresh after checking USB debugging."
                        : status.ErrorMessage)
                    : "A previous session needs cleanup. Reconnect the tablet and run Stop-VideoCam.cmd.";
                _messageLabel.ForeColor = ErrorText;
                if (_closePending)
                {
                    MarkShutdownBlocked(engineError
                        ? "The final status check could not confirm safe cleanup."
                        : "The final status still reports pending cleanup.");
                }
                return;
            }

            if (CleanupFailureRemembered())
            {
                _safeStatusConfirmed = false;
                _statusCheckRequiredForStart = true;
                SetStartButtonEnabled(false);
                _stopButton.Enabled = false;
                _sessionValue.Text = "Recovery needed";
                _statusIndicator.SetStatus("CLEANUP NEEDED", Red);
                _signalPath.SetState(false, "Recovery needed");
                _messageLabel.Text = "A previous cleanup attempt was not confirmed. Reconnect the tablet and run Stop-VideoCam.cmd before using VideoCam again.";
                _messageLabel.ForeColor = ErrorText;
                if (_closePending)
                {
                    MarkShutdownBlocked(CleanupFailureReason());
                }
                return;
            }

            _safeStatusConfirmed = true;
            _statusCheckRequiredForStart = false;
            if (status.SessionActive || _running)
            {
                _sessionValue.Text = "Active";
            }
            else
            {
                _sessionValue.Text = "Idle";
            }
            if (!_running)
            {
                SetStartButtonEnabled(SessionSafety.CanEnableStart(
                    _closePending,
                    _running,
                    _engine.IsRunning,
                    _statusCheckRequiredForStart,
                    _safeStatusConfirmed,
                    _terminalEventPending,
                    status));
                _stopButton.Enabled = false;
            }
            Color color = status.Connected ? Green : Muted;
            string text = status.Connected ? "CONNECTED" : "WAITING FOR USB";
            _statusIndicator.SetStatus(text, color);
            _signalPath.SetState(status.Connected, status.Connected ? "USB ready" : "Waiting for USB");
            if (!string.IsNullOrEmpty(status.ErrorMessage))
            {
                _messageLabel.Text = status.ErrorMessage;
                _messageLabel.ForeColor = ErrorText;
            }
            else if (!_running)
            {
                _messageLabel.Text = status.Connected && _startButton.Enabled
                    ? "READY — click Start camera"
                    : "Connect the tablet with USB debugging enabled, then select Start camera.";
                _messageLabel.ForeColor = Muted;
            }
            if (SessionSafety.CanCompleteShutdown(
                _closePending,
                _running,
                _engine.IsRunning,
                _shutdownBlocked,
                _stoppedEventApplied,
                _terminalCleanupConfirmed,
                _processExitObserved,
                _safeStatusConfirmed,
                _terminalEventPending))
            {
                CompleteConfirmedShutdown();
            }
        }

        private void ApplyUiState(string state, bool connected, Color color, string message)
        {
            _connected = connected;
            _state = state;
            _statusIndicator.SetStatus(state == "streaming" ? "STREAMING" : state.ToUpperInvariant(), color);
            _signalPath.SetState(connected, state.Replace('_', ' '));
            _sessionValue.Text = state.Replace('_', ' ');
            _messageLabel.Text = message;
            _messageLabel.ForeColor = color == Red ? ErrorText : Muted;
            SetStartButtonEnabled(false);
            _stopButton.Enabled = _running || _engine.IsRunning;
        }

        private void ApplyError(string message)
        {
            _state = "error";
            _statusIndicator.SetStatus("ACTION NEEDED", Red);
            _signalPath.SetState(false, "Action needed");
            _sessionValue.Text = "Error";
            _messageLabel.Text = JsonProtocol.SanitizeMessage(message);
            _messageLabel.ForeColor = ErrorText;
            SetStartButtonEnabled(false);
            _stopButton.Enabled = _engine.IsRunning;
            if (_closePending)
            {
                MarkShutdownBlocked("The final status check could not confirm safe cleanup.");
            }
            else if (!_engine.IsRunning)
            {
                _safeStatusConfirmed = false;
                _statusCheckRequiredForStart = true;
            }
        }

        private void ApplyStatusCheckFailure(string message)
        {
            _safeStatusConfirmed = false;
            _statusCheckRequiredForStart = true;
            SetStartButtonEnabled(false);
            _stopButton.Enabled = false;
            if (_closePending)
            {
                MarkShutdownBlocked("The final status check could not confirm safe cleanup.");
                return;
            }

            _state = "error";
            _statusIndicator.SetStatus("ACTION NEEDED", Red);
            _signalPath.SetState(false, "Action needed");
            _sessionValue.Text = "Recovery needed";
            _messageLabel.Text = JsonProtocol.SanitizeMessage(message) +
                " Refresh after checking the tablet connection.";
            _messageLabel.ForeColor = ErrorText;
        }

        private void SetStartButtonEnabled(bool enabled)
        {
            _startButton.Enabled = enabled;
            _startButton.BackColor = enabled ? Orange : Inset;
            _startButton.ForeColor = enabled ? Chassis : Muted;
            _startButton.Cursor = enabled ? Cursors.Hand : Cursors.Default;
            _startButton.TabStop = enabled;
            _startButton.FlatAppearance.BorderSize = enabled ? 2 : 1;
            _startButton.FlatAppearance.BorderColor = enabled
                ? Color.FromArgb(255, 190, 108)
                : Color.FromArgb(92, 103, 103);
            _startButton.FlatAppearance.MouseOverBackColor = enabled
                ? Color.FromArgb(249, 157, 70)
                : Inset;
            _startButton.FlatAppearance.MouseDownBackColor = enabled
                ? Color.FromArgb(218, 112, 34)
                : Inset;
            _startButton.AccessibleDescription = enabled
                ? "Ready — click Start camera to begin the USB camera bridge."
                : "Start camera is unavailable until the tablet status is verified.";
            _startButton.Invalidate();
            RefreshTrayMenu();
            if (enabled && _connected && !_running && !_closePending)
            {
                _messageLabel.Text = "READY — click Start camera";
                _messageLabel.ForeColor = Muted;
            }
        }

        private static bool IsCleanupFailureCode(string code)
        {
            return string.Equals(code, "stop_timeout", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(code, "recovery_stop", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(code, "recovery_timeout", StringComparison.OrdinalIgnoreCase);
        }

        private bool CleanupFailureRemembered()
        {
            return _cleanupFailureRemembered || _engine.CleanupFailureRemembered;
        }

        private string CleanupFailureReason()
        {
            if (!string.IsNullOrEmpty(_cleanupFailureReason))
            {
                return _cleanupFailureReason;
            }
            string engineReason = _engine.CleanupFailureReason;
            return string.IsNullOrEmpty(engineReason)
                ? "A previous cleanup attempt did not complete."
                : engineReason;
        }

        private void RememberCleanupFailure(string reason)
        {
            _cleanupFailureRemembered = true;
            _cleanupFailureReason = JsonProtocol.SanitizeMessage(reason);
        }

        private void BeginShutdown()
        {
            if (_closePending) return;
            bool activeEngine = _engine.IsRunning || _running;
            bool priorCleanupFailure = CleanupFailureRemembered();
            _closePending = true;
            _shutdownBlocked = priorCleanupFailure;
            _statusPollGeneration++;
            _statusPollRerunPending = false;
            _statusCheckRequiredForStart = true;
            _safeStatusConfirmed = false;
            if (priorCleanupFailure)
            {
                _awaitingSafeStatusCheck = false;
                _terminalCleanupConfirmed = false;
                MarkShutdownBlocked(CleanupFailureReason());
                return;
            }
            if (activeEngine && !_stoppedEventApplied)
            {
                _stoppedEventApplied = false;
                _terminalEventPending = false;
                _terminalCleanupConfirmed = false;
                _processExitObserved = false;
            }
            SetStartButtonEnabled(false);
            _stopButton.Enabled = false;
            _statusIndicator.SetStatus("STOPPING", Amber);
            _signalPath.SetState(false, "Stopping");
            _sessionValue.Text = "Stopping";
            _messageLabel.Text = "Stopping the camera bridge and confirming USB mapping cleanup…";
            _messageLabel.ForeColor = Amber;
            if (_engine.IsRunning || _running)
            {
                _running = true;
                try
                {
                    _engine.Stop();
                }
                catch (Exception ex)
                {
                    MarkShutdownBlocked("Stop could not be sent. " + JsonProtocol.SanitizeMessage(ex.Message));
                }
            }
            else
            {
                _awaitingSafeStatusCheck = true;
                BeginStatusPoll();
            }
        }

        private void MarkShutdownBlocked(string reason)
        {
            if (!_closePending) return;
            _shutdownBlocked = true;
            SetStartButtonEnabled(false);
            _stopButton.Enabled = false;
            _statusIndicator.SetStatus("CLEANUP NEEDED", Red);
            _signalPath.SetState(false, "Recovery needed");
            _sessionValue.Text = "Recovery needed";
            _messageLabel.Text = JsonProtocol.SanitizeMessage(reason) +
                " Reconnect the tablet and run Stop-VideoCam.cmd. Click Close again to review the pending cleanup warning.";
            _messageLabel.ForeColor = ErrorText;
        }

        private void CompleteConfirmedShutdown()
        {
            if (!SessionSafety.CanCompleteShutdown(
                _closePending,
                _running,
                _engine.IsRunning,
                _shutdownBlocked,
                _stoppedEventApplied,
                _terminalCleanupConfirmed,
                _processExitObserved,
                _safeStatusConfirmed,
                _terminalEventPending)) return;
            _closePending = false;
            _shutdownBlocked = false;
            _allowClose = true;
            SetStartButtonEnabled(false);
            try
            {
                BeginInvoke((MethodInvoker)delegate
                {
                    if (!IsDisposed) Close();
                });
            }
            catch (InvalidOperationException) { }
        }

        private void ConfirmUncleanClose()
        {
            if (_shutdownPromptOpen) return;
            _shutdownPromptOpen = true;
            string processWarning = _engine.IsRunning
                ? "The camera engine may still be running."
                : (_shutdownBlocked
                    ? "The bounded shutdown window ended before cleanup was confirmed."
                    : "The engine exit or cleanup state is not fully confirmed.");
            DialogResult answer = DialogResult.No;
            try
            {
                answer = MessageBox.Show(
                    "VideoCam cannot confirm that its USB mapping is fully cleaned up. " + processWarning + "\n\n" +
                    "Closing now will not kill an unknown process or remove global ADB state. You may need to reconnect the tablet and run Stop-VideoCam.cmd. Close anyway?",
                    "Cleanup still pending",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Warning,
                    MessageBoxDefaultButton.Button2);
            }
            finally
            {
                _shutdownPromptOpen = false;
            }
            if (answer == DialogResult.Yes)
            {
                _allowClose = true;
                try
                {
                    BeginInvoke((MethodInvoker)delegate { Close(); });
                }
                catch (InvalidOperationException) { }
            }
        }

        private void DisposeTrayResources()
        {
            if (_trayResourcesDisposed) return;
            _trayResourcesDisposed = true;
            if (_notifyIcon != null)
            {
                try
                {
                    _notifyIcon.Visible = false;
                    _notifyIcon.ContextMenuStrip = null;
                    _notifyIcon.Icon = null;
                }
                catch (Exception) { }
                _notifyIcon.Dispose();
                _notifyIcon = null;
            }
            if (_trayMenu != null)
            {
                _trayMenu.Dispose();
                _trayMenu = null;
            }
            if (_trayIcon != null)
            {
                _trayIcon.Dispose();
                _trayIcon = null;
            }
        }

        private void DisposePreviewResources()
        {
            StopPreviewTimer();
            if (_previewControl != null)
            {
                _previewControl.SetReader(null);
            }
            if (_previewReader != null)
            {
                _previewReader.Dispose();
                _previewReader = null;
            }
            if (_previewTimer != null)
            {
                _previewTimer.Dispose();
                _previewTimer = null;
            }
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                DisposePreviewResources();
                DisposeTrayResources();
            }
            base.Dispose(disposing);
        }

        private void OnKeyDown(object sender, KeyEventArgs args)
        {
            if (args.KeyCode == Keys.Enter && _startButton.Enabled)
            {
                OnStartClicked(_startButton, EventArgs.Empty);
                args.Handled = true;
            }
            else if (args.KeyCode == Keys.Enter && _stopButton.Enabled)
            {
                OnStopClicked(_stopButton, EventArgs.Empty);
                args.Handled = true;
            }
            else if (args.Control && args.KeyCode == Keys.R)
            {
                BeginStatusPoll();
                args.Handled = true;
            }
        }

        private void OnFormClosing(object sender, FormClosingEventArgs args)
        {
            if (_allowClose)
            {
                _closing = true;
                _statusPollGeneration++;
                _pollTimer.Stop();
                StopPreviewTimer();
                DisposeTrayResources();
                _engine.Dispose();
                return;
            }
            if (_closePending)
            {
                args.Cancel = true;
                if (_shutdownBlocked)
                {
                    ConfirmUncleanClose();
                }
                return;
            }
            if (SessionSafety.MustVerifyBeforeClose(
                _engine.IsRunning,
                _running,
                _awaitingSafeStatusCheck,
                _statusCheckRequiredForStart,
                _safeStatusConfirmed))
            {
                args.Cancel = true;
                BeginShutdown();
                return;
            }
            _closing = true;
            _statusPollGeneration++;
            _pollTimer.Stop();
            StopPreviewTimer();
            DisposeTrayResources();
            _engine.Dispose();
        }
    }

    internal static class StatusPollGate
    {
        internal static bool CanApply(int requestGeneration, int currentGeneration, bool running, bool processRunning)
        {
            return requestGeneration == currentGeneration && !running && !processRunning;
        }

        internal static bool ShouldRerunFinalCheck(
            bool rerunRequested,
            bool closePending,
            bool awaitingSafeStatusCheck,
            bool closing)
        {
            return rerunRequested && closePending && awaitingSafeStatusCheck && !closing;
        }
    }

    internal static class CleanupFailureMemory
    {
        internal static bool Remember(string code, out string reason)
        {
            reason = "";
            if (string.Equals(code, "stop_timeout", StringComparison.OrdinalIgnoreCase))
            {
                reason = "Stop timed out.";
                return true;
            }
            if (string.Equals(code, "recovery_stop", StringComparison.OrdinalIgnoreCase))
            {
                reason = "Scoped cleanup did not run.";
                return true;
            }
            if (string.Equals(code, "recovery_timeout", StringComparison.OrdinalIgnoreCase))
            {
                reason = "Scoped cleanup timed out.";
                return true;
            }
            return false;
        }
    }

    internal static class SessionSafety
    {
        internal static bool ShouldEnterBlockedShutdown(bool priorCleanupFailure)
        {
            return priorCleanupFailure;
        }

        internal static bool MustVerifyBeforeClose(
            bool processRunning,
            bool running,
            bool awaitingSafeStatusCheck,
            bool statusCheckRequired,
            bool safeStatusConfirmed)
        {
            return processRunning || running || awaitingSafeStatusCheck || statusCheckRequired || !safeStatusConfirmed;
        }

        internal static bool IsSafeStatus(EngineStatus status)
        {
            if (status == null || status.CleanupPending || status.SessionActive)
            {
                return false;
            }

            string state = status.State ?? "";
            if (string.Equals(state, "error", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(state, "cleanup_pending", StringComparison.OrdinalIgnoreCase))
            {
                return false;
            }

            return string.Equals(state, "ready", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(state, "disconnected", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(state, "connected", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(state, "waiting_for_usb", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(state, "stopped", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(state, "idle", StringComparison.OrdinalIgnoreCase);
        }

        internal static bool CanEnableStart(
            bool closePending,
            bool running,
            bool processRunning,
            bool statusCheckRequired,
            bool safeStatusConfirmed,
            bool terminalEventPending,
            EngineStatus status)
        {
            return !closePending && !running && !processRunning && !statusCheckRequired &&
                !terminalEventPending && safeStatusConfirmed && IsSafeStatus(status);
        }

        internal static bool CanCompleteShutdown(
            bool closePending,
            bool running,
            bool processRunning,
            bool shutdownBlocked,
            bool stoppedEventApplied,
            bool terminalCleanupConfirmed,
            bool processExitObserved,
            bool safeStatusConfirmed,
            bool terminalEventPending)
        {
            if (!closePending || running || processRunning || shutdownBlocked || terminalEventPending)
            {
                return false;
            }

            bool authoritativeStopped = stoppedEventApplied && terminalCleanupConfirmed;
            bool verifiedUnexpectedExit = processExitObserved && safeStatusConfirmed;
            bool verifiedIdle = safeStatusConfirmed && !stoppedEventApplied && !processExitObserved;
            return authoritativeStopped || verifiedUnexpectedExit || verifiedIdle;
        }
    }

    internal static class TrayState
    {
        internal static bool ShouldHideOnMinimize(bool minimizeToTray, bool closing, bool alreadyHidden)
        {
            return minimizeToTray && !closing && !alreadyHidden;
        }

        internal static bool IsStopMode(bool running, bool processRunning)
        {
            return running || processRunning;
        }

        internal static string ActionText(bool stopMode)
        {
            return stopMode ? "Stop camera" : "Start camera";
        }

        internal static bool ActionEnabled(bool stopMode, bool startEnabled, bool stopEnabled)
        {
            return stopMode ? stopEnabled : startEnabled;
        }
    }

    internal static class SelfTest
    {
        internal static int Run()
        {
            try
            {
                string root = RootLocator.Find(AppDomain.CurrentDomain.BaseDirectory);
                RootLocator.Validate(root);
                EngineStatus status = JsonProtocol.ParseStatus(
                    "{\"version\":1,\"status\":\"connected\",\"device\":{\"connected\":true,\"name\":\"OnePlus Pad\",\"model\":\"OPD2203\",\"serial\":\"hidden\"},\"camera\":{\"source\":\"Front camera (Camera2)\"},\"session\":{\"active\":false,\"cleanup_pending\":false},\"error\":null}");
                if (!status.Connected || status.CleanupPending) throw new InvalidDataException("Status fixture failed.");
                EngineEvent streaming = JsonProtocol.ParseEvent(
                    "{\"version\":1,\"state\":\"streaming\",\"stats\":{\"decoded\":12,\"dropped\":1}}");
                if (streaming == null || streaming.Decoded != 12 || streaming.Dropped != 1) throw new InvalidDataException("Event fixture failed.");
                EngineEvent previewReady = JsonProtocol.ParseEvent(
                    "{\"version\":1,\"event\":\"preview_ready\",\"preview\":{\"transport\":\"named_memory_map\",\"name\":\"Local\\\\VideoCam.Preview.v1.123.abcdef\",\"width\":320,\"height\":180,\"stride\":1280,\"pixel_format\":\"BGRA32\",\"fps\":4,\"header_bytes\":64,\"slot_count\":2,\"slot_bytes\":230400}}");
                if (previewReady == null || !previewReady.PreviewReady || previewReady.Preview == null ||
                    previewReady.Preview.Name.IndexOf("Local\\VideoCam.Preview.v1.", StringComparison.Ordinal) != 0)
                    throw new InvalidDataException("Preview-ready fixture failed.");
                EngineEvent previewRejected = JsonProtocol.ParseEvent(
                    "{\"version\":1,\"event\":\"preview_ready\",\"preview\":{\"transport\":\"named_memory_map\",\"name\":\"Global\\\\VideoCam.Preview.v1.123.abcdef\",\"width\":99999,\"height\":180,\"stride\":1280,\"pixel_format\":\"BGRA32\",\"fps\":4,\"header_bytes\":64,\"slot_count\":2,\"slot_bytes\":230400}}");
                if (previewRejected == null || !previewRejected.PreviewUnavailable || previewRejected.PreviewReady)
                    throw new InvalidDataException("Unsafe preview metadata was accepted.");
                byte[] previewMap = new byte[PreviewDescriptor.MapBytes];
                byte[] previewFrame = new byte[PreviewDescriptor.SlotBytes];
                Buffer.BlockCopy(PreviewDescriptor.Magic, 0, previewMap, 0, PreviewDescriptor.Magic.Length);
                WriteUInt32(previewMap, 8, 1);
                WriteUInt32(previewMap, 12, PreviewDescriptor.Width);
                WriteUInt32(previewMap, 16, PreviewDescriptor.Height);
                WriteUInt32(previewMap, 20, PreviewDescriptor.Stride);
                WriteUInt32(previewMap, 24, PreviewDescriptor.SlotCount);
                WriteUInt32(previewMap, 28, PreviewDescriptor.SlotBytes);
                WriteUInt32(previewMap, 32, 0);
                WriteUInt32(previewMap, 36, 0);
                WriteUInt64(previewMap, 40, 2);
                WriteUInt64(previewMap, 48, 0);
                WriteUInt64(previewMap, 56, 17);
                previewMap[PreviewDescriptor.HeaderBytes] = 11;
                previewMap[PreviewDescriptor.HeaderBytes + 1] = 22;
                previewMap[PreviewDescriptor.HeaderBytes + 2] = 33;
                previewMap[PreviewDescriptor.HeaderBytes + 3] = 255;
                ulong previewCounter;
                if (!PreviewBuffer.TryRead(previewMap, previewFrame, out previewCounter) ||
                    previewCounter != 17 || previewFrame[0] != 11 || previewFrame[3] != 255)
                    throw new InvalidDataException("Preview seqlock fixture failed.");
                WriteUInt64(previewMap, 40, 3);
                if (PreviewBuffer.TryRead(previewMap, previewFrame, out previewCounter))
                    throw new InvalidDataException("Torn preview frame was accepted.");
                WriteUInt64(previewMap, 40, 2);
                WriteUInt32(previewMap, 32, 2);
                if (PreviewBuffer.TryRead(previewMap, previewFrame, out previewCounter))
                    throw new InvalidDataException("Invalid preview slot was accepted.");
                if (EngineArguments.Build(true).IndexOf("--no-preview", StringComparison.Ordinal) >= 0 ||
                    EngineArguments.Build(false).IndexOf("--no-preview", StringComparison.Ordinal) < 0 ||
                    !TrayState.ActionEnabled(false, true, false) ||
                    TrayState.ActionEnabled(false, false, true))
                    throw new InvalidDataException("Preview option or tray integration state was incorrect.");
                EngineEvent stopped = JsonProtocol.ParseEvent(
                    "{\"version\":1,\"event\":\"stopped\",\"cleanup\":{\"mapping_removed\":true,\"process_stopped\":true,\"pending\":false}}");
                if (stopped == null || !stopped.ForwardRemoved || !stopped.ProcessStopped || stopped.CleanupPending) throw new InvalidDataException("Cleanup fixture failed.");
                Dictionary<string, object> ignored;
                if (JsonProtocol.TryObject("not-json", out ignored)) throw new InvalidDataException("Invalid JSON was accepted.");
                bool statusVersionRejected = false;
                try
                {
                    JsonProtocol.ParseStatus("{\"status\":\"ready\",\"device\":{\"connected\":false},\"session\":{\"active\":false,\"cleanup_pending\":false}}");
                }
                catch (InvalidDataException) { statusVersionRejected = true; }
                if (!statusVersionRejected) throw new InvalidDataException("Missing status protocol version was accepted.");
                bool fractionalStatusVersionRejected = false;
                try
                {
                    JsonProtocol.ParseStatus("{\"version\":1.0,\"status\":\"ready\",\"device\":{\"connected\":false},\"session\":{\"active\":false,\"cleanup_pending\":false}}");
                }
                catch (InvalidDataException) { fractionalStatusVersionRejected = true; }
                if (!fractionalStatusVersionRejected) throw new InvalidDataException("Fractional status protocol version was accepted.");
                if (JsonProtocol.ParseEvent("{\"version\":\"1\",\"event\":\"state\",\"state\":\"ready\"}") != null)
                    throw new InvalidDataException("String event protocol version was accepted.");
                if (JsonProtocol.ParseEvent("{\"version\":true,\"event\":\"state\",\"state\":\"ready\"}") != null)
                    throw new InvalidDataException("Boolean event protocol version was accepted.");
                if (JsonProtocol.ParseEvent("{\"version\":2,\"event\":\"state\",\"state\":\"ready\"}") != null)
                    throw new InvalidDataException("Unsupported event protocol version was accepted.");
                if (StatusPollGate.CanApply(3, 4, false, false)) throw new InvalidDataException("Stale status poll was accepted.");
                if (StatusPollGate.CanApply(4, 4, true, false)) throw new InvalidDataException("Running status poll was accepted.");
                if (StatusPollGate.CanApply(4, 4, false, true)) throw new InvalidDataException("Live process status poll was accepted.");
                if (!StatusPollGate.CanApply(4, 4, false, false)) throw new InvalidDataException("Idle status poll was rejected.");
                if (!StatusPollGate.ShouldRerunFinalCheck(true, true, true, false))
                    throw new InvalidDataException("A stale final status poll did not request its required rerun.");
                if (StatusPollGate.ShouldRerunFinalCheck(true, true, true, true))
                    throw new InvalidDataException("A closing form requested a status poll rerun.");
                if (StatusPollGate.ShouldRerunFinalCheck(false, true, true, false))
                    throw new InvalidDataException("An idle status poll created an unrequested rerun.");
                EngineStatus safe = new EngineStatus { State = "ready" };
                if (!SessionSafety.IsSafeStatus(safe)) throw new InvalidDataException("Safe status was rejected.");
                EngineStatus pending = new EngineStatus { State = "cleanup_pending", CleanupPending = true };
                if (SessionSafety.IsSafeStatus(pending)) throw new InvalidDataException("Pending cleanup status was accepted.");
                if (!SessionSafety.MustVerifyBeforeClose(false, false, false, true, false))
                    throw new InvalidDataException("An unverified idle close was allowed.");
                if (SessionSafety.MustVerifyBeforeClose(false, false, false, false, true))
                    throw new InvalidDataException("A verified idle close was blocked.");
                if (SessionSafety.CanEnableStart(false, false, false, true, true, false, safe))
                    throw new InvalidDataException("Start was enabled before the required status check.");
                if (SessionSafety.CanEnableStart(false, false, false, false, true, true, safe))
                    throw new InvalidDataException("Start was enabled while a terminal event was still pending.");
                if (!SessionSafety.CanEnableStart(false, false, false, false, true, false, safe))
                    throw new InvalidDataException("Verified idle status did not enable Start.");
                if (!SessionSafety.CanCompleteShutdown(true, false, false, false, false, false, true, true, false))
                    throw new InvalidDataException("A safe status after engine exit did not permit shutdown.");
                if (!SessionSafety.CanCompleteShutdown(true, false, false, false, false, false, false, true, false))
                    throw new InvalidDataException("A verified idle status did not permit shutdown.");
                if (SessionSafety.CanCompleteShutdown(true, false, false, false, false, false, true, false, false))
                    throw new InvalidDataException("An unverified engine exit permitted shutdown.");
                if (SessionSafety.CanCompleteShutdown(true, false, false, true, true, true, true, true, false))
                    throw new InvalidDataException("Blocked cleanup permitted automatic shutdown.");
                if (!TrayState.ShouldHideOnMinimize(true, false, false) ||
                    TrayState.ShouldHideOnMinimize(false, false, false) ||
                    TrayState.ShouldHideOnMinimize(true, true, false) ||
                    TrayState.ShouldHideOnMinimize(true, false, true))
                    throw new InvalidDataException("Tray minimize gate was incorrect.");
                if (!TrayState.IsStopMode(false, true) || !TrayState.IsStopMode(true, false) ||
                    TrayState.IsStopMode(false, false) ||
                    TrayState.ActionText(true) != "Stop camera" || TrayState.ActionText(false) != "Start camera" ||
                    !TrayState.ActionEnabled(true, false, true) || TrayState.ActionEnabled(true, true, false) ||
                    !TrayState.ActionEnabled(false, true, false) || TrayState.ActionEnabled(false, false, true))
                    throw new InvalidDataException("Tray action state was incorrect.");
                string rememberedReason;
                if (!CleanupFailureMemory.Remember("stop_timeout", out rememberedReason))
                    throw new InvalidDataException("Stop timeout was not remembered.");
                if (CleanupFailureMemory.Remember("recovery_stop", out rememberedReason) == false ||
                    CleanupFailureMemory.Remember("recovery_timeout", out rememberedReason) == false)
                    throw new InvalidDataException("Recovery failure was not remembered.");
                if (CleanupFailureMemory.Remember("protocol", out rememberedReason))
                    throw new InvalidDataException("A non-cleanup error was remembered as cleanup failure.");
                if (!SessionSafety.ShouldEnterBlockedShutdown(true))
                    throw new InvalidDataException("A prior cleanup failure was forgotten at close.");
                if (SessionSafety.ShouldEnterBlockedShutdown(false))
                    throw new InvalidDataException("A clean idle close was blocked by prior-failure state.");
                if (SessionSafety.CanCompleteShutdown(true, false, false, true, false, false, true, true, false))
                    throw new InvalidDataException("Prior cleanup failure permitted automatic shutdown.");
                if (ContrastRatio(Color.FromArgb(35, 41, 45), Color.FromArgb(240, 138, 50)) < 4.5 ||
                    ContrastRatio(Color.FromArgb(255, 190, 184), Color.FromArgb(48, 55, 59)) < 4.5)
                    throw new InvalidDataException("Action or error text contrast is below 4.5:1.");
                return 0;
            }
            catch (Exception)
            {
                return 1;
            }
        }

        private static void WriteUInt32(byte[] buffer, int offset, uint value)
        {
            buffer[offset] = (byte)(value & 0xffU);
            buffer[offset + 1] = (byte)((value >> 8) & 0xffU);
            buffer[offset + 2] = (byte)((value >> 16) & 0xffU);
            buffer[offset + 3] = (byte)((value >> 24) & 0xffU);
        }

        private static void WriteUInt64(byte[] buffer, int offset, ulong value)
        {
            WriteUInt32(buffer, offset, (uint)(value & 0xffffffffUL));
            WriteUInt32(buffer, offset + 4, (uint)(value >> 32));
        }

        private static double ContrastRatio(Color first, Color second)
        {
            double firstLuminance = RelativeLuminance(first);
            double secondLuminance = RelativeLuminance(second);
            double lighter = Math.Max(firstLuminance, secondLuminance);
            double darker = Math.Min(firstLuminance, secondLuminance);
            return (lighter + 0.05) / (darker + 0.05);
        }

        private static double RelativeLuminance(Color color)
        {
            return 0.2126 * Linearize(color.R / 255.0) +
                0.7152 * Linearize(color.G / 255.0) +
                0.0722 * Linearize(color.B / 255.0);
        }

        private static double Linearize(double value)
        {
            return value <= 0.03928 ? value / 12.92 : Math.Pow((value + 0.055) / 1.055, 2.4);
        }
    }
}
