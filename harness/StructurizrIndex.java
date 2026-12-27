import com.fasterxml.jackson.databind.ObjectMapper;
import com.structurizr.dsl.Features;
import com.structurizr.dsl.StructurizrDslParser;
import com.structurizr.model.Element;
import com.structurizr.model.ModelItem;
import com.structurizr.model.Relationship;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.Map;

/** Local model-API bridge; the Python command owns input and evidence binding. */
public class StructurizrIndex {
    private static String identifier(ModelItem item) {
        String id = item.getProperties().get("structurizr.dsl.identifier");
        // The parser assigns random UUID identifiers to anonymous model items.
        return id == null || id.matches("[a-f0-9-]{36}") ? item.getCanonicalName() : id;
    }

    public static void main(String[] args) throws Exception {
        StructurizrDslParser parser = new StructurizrDslParser();
        parser.setRestricted(true);
        for (String feature : new String[] {
                Features.INCLUDE, Features.HTTP, Features.HTTPS,
                Features.ENVIRONMENT, Features.FILE_SYSTEM, Features.PLUGINS,
                Features.SCRIPTS, Features.COMPONENT_FINDER,
                Features.DOCUMENTATION, Features.DECISIONS}) {
            parser.getFeatures().disable(feature);
        }
        parser.parse(new String(System.in.readAllBytes(), StandardCharsets.UTF_8));
        var model = parser.getWorkspace().getModel();
        var elements = new ArrayList<Map<String, Object>>();
        for (Element element : model.getElements()) {
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("id", identifier(element));
            row.put("modelId", element.getId());
            row.put("name", element.getName());
            row.put("type", element.getClass().getSimpleName());
            row.put("description", element.getDescription());
            row.put("parent", element.getParent() == null ? null : identifier(element.getParent()));
            row.put("canonicalName", element.getCanonicalName());
            elements.add(row);
        }
        var relationships = new ArrayList<Map<String, Object>>();
        for (Relationship relation : model.getRelationships()) {
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("id", identifier(relation));
            row.put("modelId", relation.getId());
            row.put("source", identifier(relation.getSource()));
            row.put("destination", identifier(relation.getDestination()));
            row.put("description", relation.getDescription());
            row.put("technology", relation.getTechnology());
            String linked = relation.getLinkedRelationshipId();
            row.put("kind", linked == null ? "explicit" : "implied");
            row.put("impliedBy", linked == null ? null : identifier(model.getRelationship(linked)));
            relationships.add(row);
        }
        elements.sort(Comparator.comparing(row -> (String) row.get("id")));
        relationships.sort(Comparator.comparing(row -> (String) row.get("id")));
        new ObjectMapper().writeValue(System.out, Map.of(
                "elements", elements, "relationships", relationships));
    }
}
