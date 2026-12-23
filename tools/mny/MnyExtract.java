import com.healthmarketscience.jackcess.*;
import com.healthmarketscience.jackcess.crypt.CryptCodecProvider;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

/**
 * Read-only extraction of the Money tables needed for import. Binary (OLE) columns are skipped; dates are
 * written as ISO strings, MONEY as plain decimals.
 *
 * <p>Folder mode: {@code java MnyExtract.java <file.mny> <outDir>} writes one JSON Lines file per table;
 * the password is read from MNY_PASSWORD.
 *
 * <p>Stream mode: {@code java MnyExtract.java <file.mny> --stream}. The password is the first line of stdin
 * (UTF-8; an empty line or the end of the stream means none), so it never appears on a command line, in the
 * environment or on disk. Stdout (UTF-8) carries only "#TABLE name" lines followed by one JSON row per line.
 * Stderr carries "name: count" or "name: absent" per table then "OK", or a single "ECHEC class: message" line
 * without stack trace. Exit codes: 0 success, 3 wrong password, 4 not a readable Money file, 1 other error,
 * 2 bad usage.
 */
public class MnyExtract {
  static final String[] TABLES = {"ACCT", "XACCT", "CAT", "PAY", "TRN", "TRN_SPLIT", "TRN_XFER", "CRNC", "SEC",
      "SP", "TRN_INV", "LOT", "SEC_SPLIT"};
  /** Without them there is nothing to import; any other table may be missing from an old Money file. */
  static final Set<String> REQUIRED = new HashSet<>(Arrays.asList("ACCT", "TRN"));

  /** The file cannot be read as a Money file: it does not open, or a mandatory table is absent (exit code 4). */
  static class NotMoneyFile extends IOException {
    NotMoneyFile(String message, Throwable cause) { super(message, cause); }
  }

  /**
   * Entry point: {@code <file.mny> --stream} runs the stream mode and exits with its code; {@code <file.mny>
   * <outDir>} runs the folder mode (exit code 1 with the stack trace on failure); anything else prints the
   * usage and exits with code 2.
   */
  public static void main(String[] a) {
    if (a.length == 2 && a[1].equals("--stream")) System.exit(stream(a[0]));
    if (a.length == 2) {
      try {
        folder(a[0], a[1]);
      } catch (Exception e) {
        e.printStackTrace();
        System.exit(1);
      }
      return;
    }
    System.err.println("Usage: MnyExtract <file.mny> <outDir>  (password in MNY_PASSWORD)\n"
        + "       MnyExtract <file.mny> --stream  (password on the first line of stdin)");
    System.exit(2);
  }

  /** Opens the file read-only; an open failure other than a wrong password is reported as {@link NotMoneyFile}. */
  static Database open(String file, String pwd) throws IOException {
    try {
      return new DatabaseBuilder(new File(file)).setReadOnly(true).setCodecProvider(new CryptCodecProvider(pwd)).open();
    } catch (IOException | RuntimeException e) {
      if (wrongPassword(e)) throw e;
      throw new NotMoneyFile(e.getClass().getSimpleName() + ": " + e.getMessage(), e);
    }
  }

  /** Folder mode: one TABLE.jsonl per table in outDir, counts on stdout, password from MNY_PASSWORD. */
  static void folder(String file, String outDir) throws IOException {
    String pwd = System.getenv().getOrDefault("MNY_PASSWORD", "");
    File out = new File(outDir); out.mkdirs();
    try (Database db = open(file, pwd)) {
      for (String name : TABLES) {
        Table t = db.getTable(name);
        if (t == null) {
          if (REQUIRED.contains(name)) throw new IOException("Table " + name + " not found: not a Money file?");
          new File(out, name + ".jsonl").delete();
          System.out.println(name + ": absent");
          continue;
        }
        int n = 0;
        try (Writer w = new OutputStreamWriter(new FileOutputStream(new File(out, name + ".jsonl")), StandardCharsets.UTF_8)) {
          for (Row r : t) { w.write(rowJson(t, r)); w.write("\n"); n++; }
        }
        System.out.println(name + ": " + n);
      }
    }
  }

  /** Stream mode (see the class comment); returns the exit code. */
  static int stream(String file) {
    PrintStream err = new PrintStream(new FileOutputStream(FileDescriptor.err), true, StandardCharsets.UTF_8);
    try {
      String pwd = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8)).readLine();
      if (pwd == null) pwd = "";
      // Stdout is a binary stream written in UTF-8, whatever the console code page; the counts go to stderr
      // only once all tables are read, so a failure never leaves a misleading "OK".
      Writer w = new BufferedWriter(new OutputStreamWriter(new FileOutputStream(FileDescriptor.out), StandardCharsets.UTF_8), 1 << 16);
      StringBuilder counts = new StringBuilder();
      try (Database db = open(file, pwd)) {
        for (String name : TABLES) {
          Table t = db.getTable(name);
          if (t == null) {
            if (REQUIRED.contains(name)) throw new NotMoneyFile("Table " + name + " not found: not a Money file?", null);
            counts.append(name).append(": absent\n");
            continue;
          }
          w.write("#TABLE " + name + "\n");
          int n = 0;
          for (Row r : t) { w.write(rowJson(t, r)); w.write("\n"); n++; }
          counts.append(name).append(": ").append(n).append('\n');
        }
      }
      w.flush();
      err.print(counts);
      err.println("OK");
      return 0;
    } catch (Throwable e) {
      err.println("ECHEC " + e.getClass().getSimpleName() + ": " + oneLine(e.getMessage()));
      return wrongPassword(e) ? 3 : e instanceof NotMoneyFile ? 4 : 1;
    }
  }

  /** True when the exception or one of its causes says the password is wrong (as Jackcess-Encrypt reports it). */
  static boolean wrongPassword(Throwable e) {
    for (Throwable t = e; t != null; t = t.getCause()) {
      if (t.getMessage() != null && t.getMessage().contains("Incorrect password")) return true;
      if (t.getCause() == t) break;
    }
    return false;
  }

  /** A message on one line, so that the failure report is a single stderr line. */
  static String oneLine(String s) { return s == null ? "" : s.replaceAll("\\s+", " ").trim(); }

  /** One row as a JSON object: OLE/BINARY columns and null values are left out. */
  static String rowJson(Table t, Row r) {
    StringBuilder sb = new StringBuilder("{");
    boolean first = true;
    for (Column c : t.getColumns()) {
      if (c.getType() == DataType.OLE || c.getType() == DataType.BINARY) continue;
      Object v = r.get(c.getName());
      if (v == null) continue;
      if (!first) sb.append(','); first = false;
      sb.append(q(c.getName())).append(':');
      if (v instanceof java.math.BigDecimal) sb.append(((java.math.BigDecimal) v).toPlainString());
      else if (v instanceof Number || v instanceof Boolean) sb.append(v.toString());
      else sb.append(q(v.toString()));
    }
    return sb.append('}').toString();
  }

  static String q(String s) {
    StringBuilder b = new StringBuilder("\"");
    for (char ch : s.toCharArray()) {
      if (ch == '"' || ch == '\\') b.append('\\').append(ch);
      else if (ch < 0x20) b.append(String.format("\\u%04x", (int) ch));
      else b.append(ch);
    }
    return b.append('"').toString();
  }
}
