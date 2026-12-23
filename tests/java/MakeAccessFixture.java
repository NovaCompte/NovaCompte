import com.healthmarketscience.jackcess.*;
import java.io.File;

/**
 * Test fixture: writes an unencrypted Access database holding fictitious ACCT and TRN tables.
 * Usage: java MakeAccessFixture.java <out.mdb> [--no-trn]
 * ACCT gets 2 rows and TRN 3 rows; --no-trn leaves the mandatory TRN table out.
 */
public class MakeAccessFixture {
  public static void main(String[] a) throws Exception {
    File out = new File(a[0]);
    out.delete();
    boolean noTrn = a.length > 1 && a[1].equals("--no-trn");
    try (Database db = DatabaseBuilder.create(Database.FileFormat.V2000, out)) {
      Table acct = new TableBuilder("ACCT")
          .addColumn(new ColumnBuilder("hacct", DataType.LONG))
          .addColumn(new ColumnBuilder("szFull", DataType.TEXT))
          .toTable(db);
      acct.addRow(1, "Compte courant é");
      acct.addRow(2, "Livret \"A\"");
      if (!noTrn) {
        Table trn = new TableBuilder("TRN")
            .addColumn(new ColumnBuilder("htrn", DataType.LONG))
            .addColumn(new ColumnBuilder("hacct", DataType.LONG))
            .addColumn(new ColumnBuilder("amt", DataType.MONEY))
            .addColumn(new ColumnBuilder("szId", DataType.TEXT))
            .toTable(db);
        trn.addRow(1, 1, new java.math.BigDecimal("12.50"), "Café");
        trn.addRow(2, 1, new java.math.BigDecimal("-3.00"), "Tab\there");
        trn.addRow(3, 2, new java.math.BigDecimal("100"), null);
      }
    }
  }
}
