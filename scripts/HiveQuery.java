import java.nio.file.*;
import java.sql.*;
import java.nio.charset.StandardCharsets;

/** Embedded Hive JDBC runner: no interactive terminal/JLine dependency. */
public class HiveQuery {
    public static void main(String[] args) {
        try {
            execute(args);
            System.exit(0);
        } catch (Throwable error) {
            error.printStackTrace(System.err);
            System.exit(1);
        }
    }

    private static void execute(String[] args) throws Exception {
        if (args.length != 1) throw new IllegalArgumentException("SQL path required");
        Class.forName("org.apache.hive.jdbc.HiveDriver");
        String sql = Files.readString(Path.of(args[0]), StandardCharsets.UTF_8)
            .replaceAll("(?m)^\\s*--[^\\r\\n]*", "");
        try (Connection conn=DriverManager.getConnection("jdbc:hive2://");
             Statement stmt=conn.createStatement()) {
            // This runner accepts only the fixed generated analytics SQL, with
            // validated table name/location and no embedded semicolons.
            for (String part:sql.split(";")) {
                if (part.isBlank()) continue;
                if (stmt.execute(part)) {
                    try (ResultSet rs=stmt.getResultSet()) {
                        int n=rs.getMetaData().getColumnCount();
                        while(rs.next()) {
                            StringBuilder line=new StringBuilder();
                            for(int i=1;i<=n;i++) {
                                if(i>1)line.append('\t');
                                String v=rs.getString(i);
                                if(v==null || v.indexOf('\t')>=0 || v.indexOf('\n')>=0)
                                    throw new IllegalStateException("unexpected TSV value");
                                line.append(v);
                            }
                            System.out.println(line);
                        }
                    }
                }
            }
        }
    }
}
