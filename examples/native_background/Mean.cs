// An independent Windows x64 console method for the Ablate scientific contract.
// Run under AppContainer via the signed sample. No external files or services.
using System;
using System.Web.Script.Serialization;

public static class Mean {
    public sealed class Signal {
        public double[] cps;
        public double[] time_s;
        public int[] background;
    }
    public sealed class Request {
        public string format;
        public string method;
        public string algorithm_version;
        public Signal input;
    }
    public static int Main() {
        var json = new JavaScriptSerializer { MaxJsonLength = 16 * 1024 * 1024 };
        var req = json.Deserialize<Request>(Console.In.ReadToEnd());
        if (req.format != "ablate.signal/1" || req.method != "background" ||
            req.algorithm_version != "1.0.0") return 2;
        var y = req.input.cps;
        int first = req.input.background[0], last = req.input.background[1];
        if (first < 0 || last <= first || last >= y.Length || req.input.time_s.Length != y.Length) return 3;
        double sum = 0;
        for (int i = first; i <= last; ++i) sum += y[i];
        Console.Write(json.Serialize(new {
            status = "ok", algorithm_version = "1.0.0", result = sum / (last - first + 1),
            diagnostics = new [] {"Arithmetic mean of background samples"}
        }));
        return 0;
    }
}
