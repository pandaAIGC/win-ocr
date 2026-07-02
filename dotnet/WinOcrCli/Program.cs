using System.Text;
using Windows.Globalization;
using Windows.Graphics.Imaging;
using Windows.Media.Ocr;
using Windows.Storage;

Console.OutputEncoding = Encoding.UTF8;

if (args.Length == 0 || args.Contains("--help") || args.Contains("-h"))
{
    PrintUsage();
    return args.Length == 0 ? 2 : 0;
}

if (args.Contains("--list-languages"))
{
    foreach (var language in OcrEngine.AvailableRecognizerLanguages)
    {
        Console.WriteLine(language.LanguageTag);
    }
    return 0;
}

var imagePath = args[0];
var languageTag = args.Length >= 2 ? args[1] : "en-US";

if (!File.Exists(imagePath))
{
    Console.Error.WriteLine($"Image not found: {imagePath}");
    return 2;
}

try
{
    var language = new Language(languageTag);
    var engine = OcrEngine.TryCreateFromLanguage(language);
    if (engine is null)
    {
        Console.Error.WriteLine($"OCR language is not available: {languageTag}");
        Console.Error.WriteLine("Available languages:");
        foreach (var available in OcrEngine.AvailableRecognizerLanguages)
        {
            Console.Error.WriteLine($"  {available.LanguageTag}");
        }
        return 3;
    }

    var file = await StorageFile.GetFileFromPathAsync(Path.GetFullPath(imagePath));
    using var stream = await file.OpenReadAsync();
    var decoder = await BitmapDecoder.CreateAsync(stream);
    using var bitmap = await decoder.GetSoftwareBitmapAsync(
        BitmapPixelFormat.Bgra8,
        BitmapAlphaMode.Premultiplied
    );

    var result = await engine.RecognizeAsync(bitmap);
    Console.Write(result.Text ?? string.Empty);
    return 0;
}
catch (Exception ex)
{
    Console.Error.WriteLine(ex.Message);
    return 1;
}

static void PrintUsage()
{
    Console.WriteLine("Usage:");
    Console.WriteLine("  WinOcrCli.exe <image-path> [language-tag]");
    Console.WriteLine("  WinOcrCli.exe --list-languages");
    Console.WriteLine();
    Console.WriteLine("Examples:");
    Console.WriteLine("  WinOcrCli.exe screenshot.png en-US");
    Console.WriteLine("  WinOcrCli.exe screenshot.png zh-CN");
}
